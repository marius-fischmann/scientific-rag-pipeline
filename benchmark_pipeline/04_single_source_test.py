import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# The script runs from its own folder, so the repo root must be added for the shared package.
sys.path.insert(0, str(REPO_ROOT))

from shared.retrieval import search


QUERIES_PATH = Path("data/processed/benchmark_pipeline/composed_queries_v2_haiku.jsonl")
CATALOG_PATH = Path("data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl")
OUTPUT_PATH = Path("data/processed/benchmark_pipeline/single_source_test.jsonl")
DEFAULT_TOP_K = 10

VERDICT_PASS = "pass"
VERDICT_SINGLE_SOURCE = "discard_single_source"
VERDICT_MISSING_ASPECT = "missing_aspect"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Check whether one paper in the top-k chunks answers a composed query alone."
    )
    parser.add_argument("--queries", type=Path, default=QUERIES_PATH)
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    return parser.parse_args()


def read_jsonl(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def normalize_whitespace(text):
    return " ".join(text.split())


def chunk_covers_evidence(chunk, evidence):
    if evidence["paragraph_id"] and evidence["paragraph_id"] in chunk["paragraph_ids"]:
        return True
    quote = normalize_whitespace(evidence["supporting_quote"])
    return bool(quote) and quote in normalize_whitespace(chunk["text"])


def covering_papers(chunks, evidence):
    return {
        chunk["doc_id"]
        for chunk in chunks
        if chunk_covers_evidence(chunk, evidence)
    }


def judge_query(chunks, evidence_a, evidence_b):
    covered_a = covering_papers(chunks, evidence_a)
    covered_b = covering_papers(chunks, evidence_b)
    single_source = sorted(covered_a & covered_b)
    if single_source:
        verdict = VERDICT_SINGLE_SOURCE
    elif not covered_a or not covered_b:
        verdict = VERDICT_MISSING_ASPECT
    else:
        verdict = VERDICT_PASS
    return {
        "verdict": verdict,
        "covering_papers_a": sorted(covered_a),
        "covering_papers_b": sorted(covered_b),
        "single_source_papers": single_source,
    }


def run_test(rows, catalog, top_k):
    results = []
    for row in rows:
        if row["status"] != "composed":
            results.append({**row, "verdict": "skipped_failed_composition"})
            continue
        chunks = search(row["query"], top_k)
        judgement = judge_query(
            chunks,
            catalog[row["evidence_a"]],
            catalog[row["evidence_b"]],
        )
        retrieved = []
        for chunk in chunks:
            retrieved.append(
                {
                    "doc_id": chunk["doc_id"],
                    "paper_title": chunk["paper_title"],
                    "section_path": chunk["section_path"],
                    "distance": round(float(chunk["_distance"]), 4),
                }
            )
        results.append({**row, **judgement, "top_k": top_k, "retrieved": retrieved})
    return results


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def print_summary(results):
    for result in results:
        print(f"{result['bridge_id']}: {result['verdict']}")
        print(f"  query: {result.get('query', '')}")
        if "covering_papers_a" in result:
            print(
                f"  papers for A: {len(result['covering_papers_a'])}, "
                f"for B: {len(result['covering_papers_b'])}, "
                f"single-source: {len(result['single_source_papers'])}"
            )


def main():
    args = parse_args()
    catalog = {row["evidence_id"]: row for row in read_jsonl(args.catalog)}
    rows = read_jsonl(args.queries)
    results = run_test(rows, catalog, args.top_k)
    write_jsonl(args.output, results)
    print_summary(results)
    print(f"Wrote {len(results)} verdicts to {args.output}")


if __name__ == "__main__":
    main()
