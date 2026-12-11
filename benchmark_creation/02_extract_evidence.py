import argparse
import json
import logging
from pathlib import Path

from evidence_extraction.copilot_cli import CopilotCli, CopilotCliError
from evidence_extraction.corpus import (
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


CORPUS_PATH = Path("data/processed/grobid/canonical_corpus.jsonl")
OUTPUT_DIR = Path("data/processed/evidence_extraction/documents")
CATALOG_PATH = Path("data/processed/evidence_extraction/evidence_catalog.jsonl")
RAW_DIR = Path("data/interim/evidence_extraction/raw")
LOG_PATH = Path("data/interim/evidence_extraction/logs/evidence_extraction.log")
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


def write_catalog(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    configure_logging()
    args = parse_args()
    if args.timeout <= 0:
        raise ValueError("--timeout must be greater than zero")
    if args.retries < 0:
        raise ValueError("--retries must not be negative")
    if not args.corpus.exists():
        raise FileNotFoundError(f"Corpus not found: {args.corpus}")

    documents = select_documents(read_corpus(args.corpus), args.doc_ids)
    prompt_template = read_prompt(args.prompt)
    cli = CopilotCli(args.copilot_command)
    try:
        cli_version = prepare_cli(cli)
    except CopilotCliError as error:
        logging.error("%s", error)
        raise SystemExit(2) from error

    catalog_rows = []
    completed = 0
    failed = 0
    for document in documents:
        output_path = args.output_dir / f"{document['doc_id']}.json"
        cached = None
        cache_is_usable = False
        if output_path.exists() and not args.force:
            cached = json.loads(output_path.read_text(encoding="utf-8"))
            cache_is_usable = (
                cached.get("document", {}).get("document_hash")
                == document_hash(document)
                and cached.get("processing", {}).get("model") == args.model
                and cached.get("processing", {}).get("prompt_version")
                == args.prompt_version
                and cached.get("processing", {}).get("status") != "failed"
            )
        if cache_is_usable and cached is not None:
            logging.info("Skipping cached result: %s", output_path)
            for item in cached.get("evidence_candidates", []):
                catalog_rows.append({
                    **item["evidence"],
                    "validation": item["validation"],
                    "document_hash": cached["document"]["document_hash"],
                    "model": cached["processing"]["model"],
                    "prompt_version": cached["processing"]["prompt_version"],
                })
            completed += 1
            continue
        if output_path.exists() and not args.force:
            logging.info("Ignoring stale or failed cached result: %s", output_path)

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
            raw_dir=RAW_DIR,
        )
        write_json(output_path, result.model_dump(mode="json"))
        catalog_rows.extend(rows)
        if result.processing.status == "failed":
            failed += 1
        else:
            completed += 1

    write_catalog(args.catalog, catalog_rows)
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
