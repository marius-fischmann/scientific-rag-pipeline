import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from pydantic import ValidationError

from evidence_extraction.copilot_cli import CopilotCli, CopilotCliError
from evidence_extraction.corpus import build_prompt_document, document_hash
from evidence_extraction.models import (
    DocumentResult,
    ExtractionResponse,
    ProcessingInfo,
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
    }
    write_json(path, payload)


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
    response = None

    for attempt in range(retries + 1):
        request_count += 1
        run = cli.run(prompt, model, timeout_seconds)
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
                status="failed",
                chunking_strategy="whole_document",
                errors=errors,
                warnings=warnings,
            ),
            evidence_candidates=[],
        )
        return result, catalog_rows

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
            status=status,
            chunking_strategy="whole_document",
            errors=errors,
            warnings=warnings,
        ),
        evidence_candidates=validated_candidates,
    )
    return result, catalog_rows


def prepare_cli(cli: CopilotCli) -> str:
    try:
        return cli.version()
    except CopilotCliError as error:
        raise CopilotCliError(str(error)) from error

