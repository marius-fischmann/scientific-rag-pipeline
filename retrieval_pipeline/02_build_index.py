from pathlib import Path

import lancedb
from sentence_transformers import SentenceTransformer

from rag_common import read_jsonl


CHUNKS_PATH = Path("data/interim/retrieval_pipeline/retrieval_chunks.jsonl")
VECTOR_DB_PATH = Path("data/processed/retrieval_pipeline/vector_db")
TABLE_NAME = "paper_chunks"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
BATCH_SIZE = 32


def embedding_text(chunk):
    return (
        f"Paper: {chunk['paper_title']}\n"
        f"Section: {chunk['section_path']}\n"
        f"{chunk['text']}"
    )


def build_index(chunks):
    model = SentenceTransformer(MODEL_NAME, device="cpu")
    vectors = model.encode(
        [embedding_text(chunk) for chunk in chunks],
        batch_size=BATCH_SIZE,
        show_progress_bar=True,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    records = [
        {**chunk, "vector": vector.tolist()}
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]

    database = lancedb.connect(str(VECTOR_DB_PATH))
    database.create_table(TABLE_NAME, records, mode="overwrite")
    return len(records), len(vectors[0])


def main():
    if not CHUNKS_PATH.exists():
        raise FileNotFoundError(
            f"Chunks not found: {CHUNKS_PATH}. Run 01_chunk_corpus.py first."
        )
    chunks = read_jsonl(CHUNKS_PATH)
    if not chunks:
        raise ValueError(f"No chunks found in {CHUNKS_PATH}")
    count, dimensions = build_index(chunks)
    print(
        f"Indexed {count} chunks with {dimensions}-dimensional vectors: "
        f"{VECTOR_DB_PATH}"
    )


if __name__ == "__main__":
    main()
