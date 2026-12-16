import argparse
import json
import logging
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# The script runs from its own folder, so the repo root must be added for the shared package.
sys.path.insert(0, str(REPO_ROOT))

from evidence_extraction.corpus import (
    count_entity_documents,
    document_full_text,
    document_hash,
    read_corpus,
    select_documents,
)
from evidence_extraction.extraction import (
    PROMPT_PATH,
    extract_document,
    prepare_cli,
    read_prompt,
    write_json,
)
from shared.copilot_cli import CopilotCli, CopilotCliError


CORPUS_PATH = Path("data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl")
OUTPUT_DIR = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/documents")
CATALOG_PATH = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl")
RAW_DIR = Path("data/interim/benchmark_pipeline/evidence_extraction/raw")
LOG_PATH = Path("data/interim/benchmark_pipeline/evidence_extraction/logs/evidence_extraction.log")
SUMMARY_PATH = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/paper_summary.jsonl")
DEFAULT_DOCUMENT_IDS = [
    "4c7b9add-9a20-5363-8c76-a1adb425f60c",
    # "a1a0bf6e-1441-5752-8f26-6b328fbf2b7a",
    # "ba005953-3170-59bf-9c03-f4df8511e8a8",
]
DEFAULT_MODEL = "claude-haiku-5.5"
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_RETRIES = 1
DEFAULT_PROMPT_VERSION = "evidence-extraction-v1"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Extract independent evidence candidates from canonical papers.",
    )
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument("--doc-ids", nargs="+", default=DEFAULT_DOCUMENT_IDS)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--prompt", type=Path, default=PROMPT_PATH)
    parser.add_argument("--prompt-version", default=DEFAULT_PROMPT_VERSION)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--copilot-command", default="copilot")
    return parser.parse_args()


def configure_logging():
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def add_corpus_entity_counts(rows: list[dict], corpus_texts: list[str]):
    for row in rows:
        row["entity_corpus_doc_counts"] = count_entity_documents(
            row.get("entities", []),
            corpus_texts,
        )


def build_summary_row(
    doc_id: str,
    title: str | None,
    status: str,
    paper_focus: str | None,
    candidates: list[dict],
    ai_credits: float | None,
    errors: list[str],
    document_hash_value: str,
    model: str,
    prompt_version: str,
) -> dict:
    return {
        "doc_id": doc_id,
        "title": title,
        "status": status,
        "paper_focus": paper_focus,
        "candidate_count": len(candidates),
        "validation_error_count": sum(
            not item["validation"]["passed"] for item in candidates
        ),
        "ai_credits": ai_credits,
        "errors": errors,
        "document_hash": document_hash_value,
        "model": model,
        "prompt_version": prompt_version,
    }


def main():
    configure_logging()
    args = parse_args()
    if args.timeout <= 0:
        raise ValueError("--timeout must be greater than zero")
    if args.retries < 0:
        raise ValueError("--retries must not be negative")
    if not args.corpus.exists():
        raise FileNotFoundError(f"Corpus not found: {args.corpus}")

    all_documents = read_corpus(args.corpus)
    documents = select_documents(all_documents, args.doc_ids)
    corpus_texts = [document_full_text(document) for document in all_documents]
    prompt_template = read_prompt(args.prompt)
    cli = CopilotCli(args.copilot_command)
    try:
        cli_version = prepare_cli(cli)
    except CopilotCliError as error:
        logging.error("%s", error)
        raise SystemExit(2) from error

    previous_summaries = {row["doc_id"]: row for row in read_jsonl(SUMMARY_PATH)}
    previous_catalog = defaultdict(list)
    for row in read_jsonl(args.catalog):
        previous_catalog[row["evidence_id"].rsplit(":", 1)[0]].append(row)
    processed_summaries = {}
    processed_catalog = {}
    completed = 0
    failed = 0
    for document in documents:
        doc_id = document["doc_id"]
        previous = previous_summaries.get(doc_id)
        cache_is_usable = (
            not args.force
            and previous is not None
            and previous.get("document_hash") == document_hash(document)
            and previous.get("model") == args.model
            and previous.get("prompt_version") == args.prompt_version
            and previous.get("status") != "failed"
        )
        if cache_is_usable:
            logging.info("Skipping cached result: %s", doc_id)
            processed_summaries[doc_id] = previous
            processed_catalog[doc_id] = previous_catalog[doc_id]
            completed += 1
            continue
        output_path = args.output_dir / f"{doc_id}.json"

        logging.info(
            "Extracting evidence from %s (%s)",
            document["doc_id"],
            document["metadata"].get("title"),
        )
        result, rows = extract_document(
            document=document,
            cli=cli,
            cli_version=cli_version,
            model=args.model,
            prompt_version=args.prompt_version,
            prompt_template=prompt_template,
            timeout_seconds=args.timeout,
            retries=args.retries,
            raw_dir=RAW_DIR / args.prompt_version,
        )
        write_json(output_path, result.model_dump(mode="json"))
        processed_catalog[doc_id] = rows
        usage = result.processing.usage
        processed_summaries[doc_id] = build_summary_row(
            doc_id=doc_id,
            title=document["metadata"].get("title"),
            status=result.processing.status,
            paper_focus=result.paper_focus,
            candidates=[
                {
                    "validation": candidate.validation.model_dump(mode="json"),
                }
                for candidate in result.evidence_candidates
            ],
            ai_credits=usage.ai_credits if usage else None,
            errors=result.processing.errors,
            document_hash_value=document_hash(document),
            model=args.model,
            prompt_version=args.prompt_version,
        )
        if result.processing.status == "failed":
            failed += 1
        else:
            completed += 1

    summary_rows = {**previous_summaries, **processed_summaries}
    catalog_rows = []
    for doc_id in summary_rows:
        if doc_id in processed_catalog:
            catalog_rows.extend(processed_catalog[doc_id])
        else:
            catalog_rows.extend(previous_catalog.get(doc_id, []))
    add_corpus_entity_counts(catalog_rows, corpus_texts)
    write_jsonl(args.catalog, catalog_rows)
    write_jsonl(SUMMARY_PATH, list(summary_rows.values()))
    logging.info(
        "Wrote %s candidates for %s completed and %s failed documents to %s",
        len(catalog_rows),
        completed,
        failed,
        args.catalog,
    )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
