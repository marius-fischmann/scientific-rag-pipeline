import argparse
import csv
import json
import logging
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# The script runs from its own folder, so the repo root must be added for the shared package.
sys.path.insert(0, str(REPO_ROOT))

from shared.copilot_cli import CopilotCli, CopilotCliError


BRIDGE_PATH = Path("data/raw/manual/bridge_candidates.tsv")
CATALOG_PATH = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl")
CORPUS_PATH = Path("data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl")
PROMPT_PATH = Path("benchmark_pipeline/query_composition/prompts/query_composition_v2.txt")
ANSWERABILITY_PROMPT_PATH = Path("benchmark_pipeline/query_composition/prompts/answerability_check_v1.txt")
OUTPUT_PATH = Path("data/processed/benchmark_pipeline/composed_queries.jsonl")
DEFAULT_STATUS = "pilot"
DEFAULT_MODEL = "claude-haiku-5.5"
DEFAULT_TIMEOUT_SECONDS = 120
MAX_QUERY_WORDS = 40
DEFAULT_PROMPT_VERSION = "query-composition-v2"
ANSWERABILITY_PROMPT_VERSION = "answerability-check-v1"

STATUS_COMPOSED = "composed"
STATUS_NOT_ANSWERABLE = "not_answerable"
STATUS_NO_SHARED_ANCHOR = "rejected_no_shared_anchor"
STATUS_FAILED = "failed"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Compose one multi-document query per bridge from two claims.",
    )
    parser.add_argument("--bridges", type=Path, default=BRIDGE_PATH)
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument("--prompt", type=Path, default=PROMPT_PATH)
    parser.add_argument("--prompt-version", default=DEFAULT_PROMPT_VERSION)
    parser.add_argument("--answerability-prompt", type=Path, default=ANSWERABILITY_PROMPT_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--status", default=DEFAULT_STATUS, help="Bridge manual_status to process")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--copilot-command", default="copilot")
    return parser.parse_args()


def read_bridges(path: Path, status: str) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return [row for row in rows if row["manual_status"] == status]


def read_evidence(path: Path, evidence_ids: set[str]) -> dict[str, dict]:
    evidence = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["evidence_id"] in evidence_ids:
                evidence[row["evidence_id"]] = row
    missing = evidence_ids - evidence.keys()
    if missing:
        raise ValueError(f"Evidence IDs not found in catalog: {sorted(missing)}")
    return evidence


def read_paper_texts(path: Path, doc_ids: set[str]) -> dict[str, str]:
    texts = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            document = json.loads(line)
            if document["doc_id"] in doc_ids:
                texts[document["doc_id"]] = paper_text(document)
    missing = doc_ids - texts.keys()
    if missing:
        raise ValueError(f"Paper IDs not found in corpus: {sorted(missing)}")
    return texts


def normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def paper_text(document: dict) -> str:
    parts = [document.get("abstract") or ""]

    def collect(sections):
        for section in sections:
            parts.extend(paragraph["text"] for paragraph in section.get("paragraphs", []))
            collect(section.get("subsections", []))

    collect(document.get("sections", []))
    return normalize_whitespace(" ".join(parts)).lower()


def contains_phrase(text: str, phrase: str) -> bool:
    pattern = rf"(?<!\w){re.escape(phrase)}(?!\w)"
    return re.search(pattern, text) is not None


def shared_entities(evidence_a: dict, evidence_b: dict, text_a: str, text_b: str) -> list[str]:
    """Entities named by either claim that occur verbatim in both papers."""
    names = {
        normalize_whitespace(entity).lower()
        for entity in evidence_a["entities"] + evidence_b["entities"]
        if entity and entity.strip()
    }
    return sorted(
        name for name in names
        if contains_phrase(text_a, name) and contains_phrase(text_b, name)
    )


def strip_code_fence(stdout: str) -> str:
    text = stdout.strip()
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        text = "\n".join(lines[1:-1]).strip()
    return text


def parse_query(stdout: str) -> str:
    payload = json.loads(strip_code_fence(stdout))
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Response has no non-empty 'query' string")
    if len(query.split()) > MAX_QUERY_WORDS:
        raise ValueError(f"Query exceeds {MAX_QUERY_WORDS} words")
    return query.strip()


def parse_answerability(stdout: str) -> dict:
    payload = json.loads(strip_code_fence(stdout))
    answerable = payload.get("answerable")
    explanation = payload.get("explanation")
    if not isinstance(answerable, bool):
        raise ValueError("Response has no boolean 'answerable' field")
    if not isinstance(explanation, str) or not explanation.strip():
        raise ValueError("Response has no non-empty 'explanation' string")
    return {"answerable": answerable, "explanation": explanation.strip()}


def run_prompt(cli, prompt, model, timeout_seconds) -> tuple[str | None, str | None]:
    run = cli.run(prompt, model, timeout_seconds)
    if run.timed_out:
        return None, f"Copilot CLI timed out after {timeout_seconds} seconds"
    if run.returncode != 0:
        return None, f"Copilot CLI exited with {run.returncode}: {run.stderr.strip()}"
    return run.stdout, None


def compose_query(cli, prompt_template, claim_a, claim_b, model, timeout_seconds) -> tuple[str | None, str | None]:
    prompt = prompt_template.replace("{claim_a}", claim_a).replace("{claim_b}", claim_b)
    stdout, error = run_prompt(cli, prompt, model, timeout_seconds)
    if error:
        return None, error
    try:
        return parse_query(stdout), None
    except (json.JSONDecodeError, ValueError) as error:
        return None, f"Could not parse response: {error}"


def check_answerability(cli, prompt_template, query, claim_a, claim_b, model, timeout_seconds) -> tuple[dict | None, str | None]:
    prompt = (
        prompt_template
        .replace("{query}", query)
        .replace("{claim_a}", claim_a)
        .replace("{claim_b}", claim_b)
    )
    stdout, error = run_prompt(cli, prompt, model, timeout_seconds)
    if error:
        return None, error
    try:
        return parse_answerability(stdout), None
    except (json.JSONDecodeError, ValueError) as error:
        return None, f"Could not parse answerability response: {error}"


def write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args()
    if args.timeout <= 0:
        raise ValueError("--timeout must be greater than zero")

    bridges = read_bridges(args.bridges, args.status)
    if not bridges:
        raise ValueError(f"No bridges with manual_status '{args.status}' in {args.bridges}")
    evidence_ids = {
        evidence_id
        for bridge in bridges
        for evidence_id in (bridge["evidence_a"], bridge["evidence_b"])
    }
    evidence = read_evidence(args.catalog, evidence_ids)
    doc_ids = {row["paper_id"] for row in evidence.values()}
    paper_texts = read_paper_texts(args.corpus, doc_ids)

    cli = CopilotCli(args.copilot_command)
    try:
        cli.ensure_available()
    except CopilotCliError as error:
        logging.error("%s", error)
        raise SystemExit(2) from error
    prompt_template = args.prompt.read_text(encoding="utf-8")
    answerability_template = args.answerability_prompt.read_text(encoding="utf-8")

    rows = []
    for bridge in bridges:
        row_a = evidence[bridge["evidence_a"]]
        row_b = evidence[bridge["evidence_b"]]
        anchors = shared_entities(
            row_a,
            row_b,
            paper_texts[row_a["paper_id"]],
            paper_texts[row_b["paper_id"]],
        )
        base_row = {
            "bridge_id": bridge["id"],
            "bridge_topic": bridge["bridge_topic"],
            "evidence_a": bridge["evidence_a"],
            "claim_a": row_a["claim"],
            "evidence_b": bridge["evidence_b"],
            "claim_b": row_b["claim"],
            "shared_entities": anchors,
            "model": args.model,
            "prompt_version": args.prompt_version,
            "answerability_prompt_version": ANSWERABILITY_PROMPT_VERSION,
        }
        if not anchors:
            logging.info("%s: rejected, no entity shared by both papers", bridge["id"])
            rows.append({
                **base_row,
                "query": None,
                "answerable": None,
                "answerability_explanation": None,
                "status": STATUS_NO_SHARED_ANCHOR,
                "error": "No entity from either claim occurs in both papers",
            })
            continue

        query, error = compose_query(
            cli, prompt_template, row_a["claim"], row_b["claim"], args.model, args.timeout,
        )
        if query is None:
            logging.info("%s: failed: %s", bridge["id"], error)
            rows.append({
                **base_row,
                "query": None,
                "answerable": None,
                "answerability_explanation": None,
                "status": STATUS_FAILED,
                "error": error,
            })
            continue

        verdict, error = check_answerability(
            cli, answerability_template, query, row_a["claim"], row_b["claim"],
            args.model, args.timeout,
        )
        if verdict is None:
            logging.info("%s: failed: %s", bridge["id"], error)
            rows.append({
                **base_row,
                "query": query,
                "answerable": None,
                "answerability_explanation": None,
                "status": STATUS_FAILED,
                "error": error,
            })
            continue

        status = STATUS_COMPOSED if verdict["answerable"] else STATUS_NOT_ANSWERABLE
        logging.info("%s: %s: %s", bridge["id"], status, query)
        rows.append({
            **base_row,
            "query": query,
            "answerable": verdict["answerable"],
            "answerability_explanation": verdict["explanation"],
            "status": status,
            "error": None,
        })

    write_jsonl(args.output, rows)
    failed = sum(row["status"] == STATUS_FAILED for row in rows)
    composed = sum(row["status"] == STATUS_COMPOSED for row in rows)
    logging.info("Wrote %s composed queries (%s failed) to %s", composed, failed, args.output)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
