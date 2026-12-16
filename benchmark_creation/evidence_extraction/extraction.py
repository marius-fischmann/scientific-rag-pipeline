import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from pydantic import ValidationError

from evidence_extraction.copilot_cli import CopilotCli, CopilotCliError
from evidence_extraction.corpus import build_prompt_document, document_hash
from evidence_extraction.models import (
    EvidenceCandidate,
    DocumentResult,
    ExtractionResponse,
    ProcessingInfo,
    UsageInfo,
    ValidatedEvidenceCandidate,
)
from evidence_extraction.validation import (
    mark_duplicate_evidence_ids,
    validate_candidate,
)


PROMPT_PATH = Path("benchmark_creation/evidence_extraction/prompts/evidence_extraction_v1.txt")
LOGGER = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def read_prompt(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8")


def write_json(path: Path, payload: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_raw_response(path: Path, prompt: str, stdout: str, stderr: str, run):
    payload = {
        "prompt": prompt,
        "stdout": stdout,
        "stderr": stderr,
        "returncode": run.returncode,
        "timed_out": run.timed_out,
        "usage": run.usage,
        "usage_error": run.usage_error,
    }
    write_json(path, payload)


def summarize_usage(payload: dict) -> UsageInfo:
    model_metrics = payload.get("modelMetrics")
    if not isinstance(model_metrics, dict):
        model_metrics = {}

    input_tokens = 0
    output_tokens = 0
    cache_read_tokens = 0
    cache_write_tokens = 0
    reasoning_tokens = 0
    request_count = 0
    for metrics in model_metrics.values():
        if not isinstance(metrics, dict):
            continue
        requests = metrics.get("requests", {})
        usage = metrics.get("usage", {})
        if isinstance(requests, dict):
            request_count += int(requests.get("count", 0))
        if isinstance(usage, dict):
            input_tokens += int(usage.get("inputTokens", 0))
            output_tokens += int(usage.get("outputTokens", 0))
            cache_read_tokens += int(usage.get("cacheReadTokens", 0))
            cache_write_tokens += int(usage.get("cacheWriteTokens", 0))
            reasoning_tokens += int(usage.get("reasoningTokens", 0))

    if not model_metrics:
        request_count = int(payload.get("totalUserRequests", 0))
        token_details = payload.get("tokenDetails", {})
        if isinstance(token_details, dict):
            input_tokens = int(
                token_details.get("input", {}).get("tokenCount", 0)
                + token_details.get("cache_read", {}).get("tokenCount", 0)
                + token_details.get("cache_write", {}).get("tokenCount", 0)
            )
            output_tokens = int(
                token_details.get("output", {}).get("tokenCount", 0)
            )

    ai_credits_status = payload.get("aiCreditsStatus")
    return UsageInfo(
        request_count=request_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        reasoning_tokens=reasoning_tokens,
        premium_request_cost=float(payload.get("totalPremiumRequestCost", 0)),
        total_nano_aiu=int(payload.get("totalNanoAiu", 0)),
        ai_credits=int(payload.get("totalNanoAiu", 0)) / 1_000_000_000,
        api_duration_ms=int(payload.get("totalApiDurationMs", 0)),
        ai_credits_status=(
            ai_credits_status if isinstance(ai_credits_status, str) else None
        ),
    )


def aggregate_usage(payloads: list[dict]) -> UsageInfo | None:
    if not payloads:
        return None
    attempts = [summarize_usage(payload) for payload in payloads]
    statuses = {
        attempt.ai_credits_status
        for attempt in attempts
        if attempt.ai_credits_status is not None
    }
    if not statuses:
        ai_credits_status = None
    elif statuses == {"complete"}:
        ai_credits_status = "complete"
    else:
        ai_credits_status = "partial"
    return UsageInfo(
        request_count=sum(attempt.request_count for attempt in attempts),
        input_tokens=sum(attempt.input_tokens for attempt in attempts),
        output_tokens=sum(attempt.output_tokens for attempt in attempts),
        total_tokens=sum(attempt.total_tokens for attempt in attempts),
        cache_read_tokens=sum(
            attempt.cache_read_tokens for attempt in attempts
        ),
        cache_write_tokens=sum(
            attempt.cache_write_tokens for attempt in attempts
        ),
        reasoning_tokens=sum(
            attempt.reasoning_tokens for attempt in attempts
        ),
        premium_request_cost=sum(
            attempt.premium_request_cost for attempt in attempts
        ),
        total_nano_aiu=sum(attempt.total_nano_aiu for attempt in attempts),
        ai_credits=sum(attempt.ai_credits for attempt in attempts),
        api_duration_ms=sum(
            attempt.api_duration_ms for attempt in attempts
        ),
        ai_credits_status=ai_credits_status,
    )


def parse_response(stdout: str) -> ExtractionResponse:
    text = stdout.strip()
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        text = "\n".join(lines[1:-1]).strip()
    payload = json.loads(text)
    return ExtractionResponse.model_validate(payload)


def assign_evidence_id(
    doc_id: str,
    index: int,
    candidate: EvidenceCandidate,
    warnings: list[str],
) -> EvidenceCandidate:
    # The model sometimes invents a different paper prefix, so IDs are set in code.
    expected = f"{doc_id}:e{index:03d}"
    if candidate.evidence_id == expected:
        return candidate
    warnings.append(
        f"Evidence ID {candidate.evidence_id} was replaced with {expected}."
    )
    return candidate.model_copy(update={"evidence_id": expected})


def extract_document(
    document: dict,
    cli: CopilotCli,
    cli_version: str,
    model: str,
    prompt_version: str,
    prompt_template: str,
    timeout_seconds: int,
    retries: int,
    raw_dir: Path,
) -> tuple[DocumentResult, list[dict]]:
    started_at = utc_now()
    started = monotonic()
    prompt_document = build_prompt_document(document)
    prompt = prompt_template.replace(
        "{{DOCUMENT_JSON}}",
        json.dumps(prompt_document, ensure_ascii=False, indent=2),
    )
    request_count = 0
    errors = []
    warnings = []
    usage_payloads = []
    response = None

    for attempt in range(retries + 1):
        request_count += 1
        run = cli.run(prompt, model, timeout_seconds)
        if run.usage is not None:
            usage_payloads.append(run.usage)
        elif run.returncode == 0:
            warnings.append(
                f"Attempt {attempt + 1}: {run.usage_error or 'usage data unavailable'}"
            )
        raw_path = raw_dir / f"{document['doc_id']}.attempt-{attempt + 1}.json"
        write_raw_response(raw_path, prompt, run.stdout, run.stderr, run)
        if run.timed_out:
            error_message = (
                f"Attempt {attempt + 1}: Copilot CLI timed out "
                f"after {timeout_seconds}s."
            )
        elif run.returncode != 0:
            error_message = (
                f"Attempt {attempt + 1}: Copilot CLI exited with {run.returncode}: "
                f"{run.stderr.strip() or 'no stderr output'}"
            )
        else:
            try:
                response = parse_response(run.stdout)
                break
            except (json.JSONDecodeError, ValidationError) as exception:
                error_message = (
                    f"Attempt {attempt + 1}: invalid extraction JSON: {exception}"
                )
        errors.append(error_message)
        LOGGER.warning("%s", error_message)

    finished_at = utc_now()
    duration_seconds = round(monotonic() - started, 3)
    validated_candidates = []
    catalog_rows = []

    if response is None:
        result = DocumentResult(
            document={
                "doc_id": document["doc_id"],
                "metadata": document.get("metadata", {}),
                "document_hash": document_hash(document),
            },
            processing=ProcessingInfo(
                copilot_cli_version=cli_version,
                model=model,
                prompt_version=prompt_version,
                started_at=started_at,
                finished_at=finished_at,
                duration_seconds=duration_seconds,
                document_sha256=document_hash(document),
                request_count=request_count,
                retry_count=max(0, request_count - 1),
                usage=aggregate_usage(usage_payloads),
                status="failed",
                chunking_strategy="whole_document",
                errors=errors,
                warnings=warnings,
            ),
            evidence_candidates=[],
        )
        return result, catalog_rows

    response.evidence_candidates = [
        assign_evidence_id(document["doc_id"], index, candidate, warnings)
        for index, candidate in enumerate(response.evidence_candidates, start=1)
    ]
    validations = [
        validate_candidate(document, candidate)
        for candidate in response.evidence_candidates
    ]
    validations = mark_duplicate_evidence_ids(
        response.evidence_candidates,
        validations,
    )
    for candidate, validation in zip(response.evidence_candidates, validations):
        record = ValidatedEvidenceCandidate(
            evidence=candidate,
            validation=validation,
        )
        validated_candidates.append(record)
        warnings.extend(validation.warnings)
        catalog_rows.append({
            **candidate.model_dump(mode="json"),
            "validation": validation.model_dump(mode="json"),
            "paper_focus": response.paper_focus,
            "document_hash": document_hash(document),
            "model": model,
            "prompt_version": prompt_version,
        })

    failed_count = sum(not validation.passed for validation in validations)
    if not response.evidence_candidates:
        status = "completed_empty"
        warnings.append("The model returned no evidence candidates.")
    elif failed_count:
        status = "completed_with_validation_errors"
    elif warnings:
        status = "completed_with_warnings"
    else:
        status = "completed"

    result = DocumentResult(
        document={
            "doc_id": document["doc_id"],
            "metadata": document.get("metadata", {}),
            "document_hash": document_hash(document),
        },
        processing=ProcessingInfo(
            copilot_cli_version=cli_version,
            model=model,
            prompt_version=prompt_version,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration_seconds,
            document_sha256=document_hash(document),
            request_count=request_count,
            retry_count=max(0, request_count - 1),
            usage=aggregate_usage(usage_payloads),
            status=status,
            chunking_strategy="whole_document",
            errors=errors,
            warnings=warnings,
        ),
        paper_focus=response.paper_focus,
        evidence_candidates=validated_candidates,
    )
    return result, catalog_rows


def prepare_cli(cli: CopilotCli) -> str:
    try:
        return cli.version()
    except CopilotCliError as error:
        raise CopilotCliError(str(error)) from error

