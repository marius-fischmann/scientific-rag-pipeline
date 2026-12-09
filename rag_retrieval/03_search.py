import argparse
import json
from pathlib import Path

import lancedb
from sentence_transformers import SentenceTransformer

from rag_common import MAX_CHUNK_WORDS


VECTOR_DB_PATH = Path("data/processed/rag_retrieval/vector_db")
TABLE_NAME = "paper_chunks"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_TOP_K = 5
OUTPUT_PATH = Path("data/interim/rag_retrieval/last_retrieval.json")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Search the local scientific-paper vector index."
    )
    parser.add_argument("query", help="Natural-language search query")
    parser.add_argument(
        "--top-k",
        type=int,
        default=DEFAULT_TOP_K,
        help=f"Number of results to return (default: {DEFAULT_TOP_K})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_PATH,
        help=f"Path for the retrieved chunks (default: {OUTPUT_PATH})",
    )
    return parser.parse_args()


def search(query, top_k):
    if top_k < 1:
        raise ValueError("--top-k must be at least 1")
    if not VECTOR_DB_PATH.exists():
        raise FileNotFoundError(
            f"Vector database not found: {VECTOR_DB_PATH}. "
            "Run 02_build_index.py first."
        )

    model = SentenceTransformer(MODEL_NAME, device="cpu")
    query_vector = model.encode(
        query,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    database = lancedb.connect(str(VECTOR_DB_PATH))
    table = database.open_table(TABLE_NAME)
    return (
        table.search(query_vector.tolist(), vector_column_name="vector")
        .metric("cosine")
        .limit(top_k)
        .to_list()
    )


def print_results(results):
    for rank, result in enumerate(results, start=1):
        score = 1.0 - float(result["_distance"])
        print(f"\n[{rank}] score={score:.4f}")
        print(f"Paper: {result['paper_title']} ({result['paper_year'] or 'unknown'})")
        print(f"Section: {result['section_path']}")
        print(f"Doc ID: {result['doc_id']}")
        print(f"Paragraphs: {', '.join(result['paragraph_ids']) or 'none'}")
        preview_words = result["text"].split()
        preview = " ".join(preview_words[:MAX_CHUNK_WORDS])
        print(preview)


def save_results(path, query, top_k, results):
    retrieved = []
    for rank, result in enumerate(results, start=1):
        retrieved.append(
            {
                "rank": rank,
                "score": 1.0 - float(result["_distance"]),
                "chunk_id": result["chunk_id"],
                "doc_id": result["doc_id"],
                "paper_title": result["paper_title"],
                "paper_year": result["paper_year"],
                "paper_doi": result["paper_doi"],
                "section_path": result["section_path"],
                "paragraph_ids": result["paragraph_ids"],
                "text": result["text"],
            }
        )

    output = {
        "query": query,
        "top_k": top_k,
        "model": MODEL_NAME,
        "result_count": len(retrieved),
        "results": retrieved,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(output, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main():
    args = parse_args()
    query = args.query.strip()
    if not query:
        raise ValueError("Query must not be empty")
    results = search(query, args.top_k)
    print_results(results)
    save_results(args.output, query, args.top_k, results)
    print(f"\nSaved {len(results)} retrieved chunks to: {args.output}")


if __name__ == "__main__":
    main()
