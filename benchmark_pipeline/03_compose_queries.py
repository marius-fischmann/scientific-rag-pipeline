import argparse
import csv
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# The script runs from its own folder, so the repo root must be added for the shared package.
sys.path.insert(0, str(REPO_ROOT))

from shared.copilot_cli import CopilotCli, CopilotCliError


BRIDGE_PATH = Path("data/raw/manual/bridge_candidates.tsv")
CATALOG_PATH = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl")
PROMPT_PATH = Path("benchmark_pipeline/query_composition/prompts/query_composition_v2.txt")
OUTPUT_PATH = Path("data/processed/benchmark_pipeline/composed_queries.jsonl")
DEFAULT_STATUS = "pilot"
DEFAULT_MODEL = "claude-haiku-5.5"
DEFAULT_TIMEOUT_SECONDS = 120
MAX_QUERY_WORDS = 40
DEFAULT_PROMPT_VERSION = "query-composition-v2"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Compose one multi-document query per bridge from two claims.",
    )
    parser.add_argument("--bridges", type=Path, default=BRIDGE_PATH)
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--prompt", type=Path, default=PROMPT_PATH)
    parser.add_argument("--prompt-version", default=DEFAULT_PROMPT_VERSION)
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


def read_claims(path: Path, evidence_ids: set[str]) -> dict[str, str]:
    claims = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["evidence_id"] in evidence_ids:
                claims[row["evidence_id"]] = row["claim"]
    missing = evidence_ids - claims.keys()
    if missing:
        raise ValueError(f"Evidence IDs not found in catalog: {sorted(missing)}")
    return claims


def parse_query(stdout: str) -> str:
    text = stdout.strip()
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        text = "\n".join(lines[1:-1]).strip()
    payload = json.loads(text)
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Response has no non-empty 'query' string")
    if len(query.split()) > MAX_QUERY_WORDS:
        raise ValueError(f"Query exceeds {MAX_QUERY_WORDS} words")
    return query.strip()


def compose_query(cli, prompt_template, claim_a, claim_b, model, timeout_seconds) -> tuple[str | None, str | None]:
    prompt = prompt_template.replace("{claim_a}", claim_a).replace("{claim_b}", claim_b)
    run = cli.run(prompt, model, timeout_seconds)
    if run.timed_out:
        return None, f"Copilot CLI timed out after {timeout_seconds} seconds"
    if run.returncode != 0:
        return None, f"Copilot CLI exited with {run.returncode}: {run.stderr.strip()}"
    try:
        return parse_query(run.stdout), None
    except (json.JSONDecodeError, ValueError) as error:
        return None, f"Could not parse response: {error}"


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
    claims = read_claims(args.catalog, evidence_ids)

    cli = CopilotCli(args.copilot_command)
    try:
        cli.ensure_available()
    except CopilotCliError as error:
        logging.error("%s", error)
        raise SystemExit(2) from error
    prompt_template = args.prompt.read_text(encoding="utf-8")

    rows = []
    for bridge in bridges:
        claim_a = claims[bridge["evidence_a"]]
        claim_b = claims[bridge["evidence_b"]]
        query, error = compose_query(cli, prompt_template, claim_a, claim_b, args.model, args.timeout)
        logging.info("%s: %s", bridge["id"], query or error)
        rows.append({
            "bridge_id": bridge["id"],
            "bridge_topic": bridge["bridge_topic"],
            "evidence_a": bridge["evidence_a"],
            "claim_a": claim_a,
            "evidence_b": bridge["evidence_b"],
            "claim_b": claim_b,
            "query": query,
            "model": args.model,
            "prompt_version": args.prompt_version,
            "status": "composed" if query else "failed",
            "error": error,
        })

    write_jsonl(args.output, rows)
    failed = sum(row["status"] == "failed" for row in rows)
    logging.info("Wrote %s queries (%s failed) to %s", len(rows) - failed, failed, args.output)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
