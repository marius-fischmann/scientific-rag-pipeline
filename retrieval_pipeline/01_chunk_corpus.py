from pathlib import Path

from rag_common import chunk_document, read_jsonl, write_jsonl


CORPUS_PATH = Path("data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl")
OUTPUT_PATH = Path("data/interim/retrieval_pipeline/retrieval_chunks.jsonl")


def build_chunks(documents):
    chunks_by_id = {}
    for document in documents:
        for chunk in chunk_document(document):
            chunks_by_id.setdefault(chunk["chunk_id"], chunk)
    return list(chunks_by_id.values())


def main():
    if not CORPUS_PATH.exists():
        raise FileNotFoundError(f"Corpus not found: {CORPUS_PATH}")
    documents = read_jsonl(CORPUS_PATH)
    chunks = build_chunks(documents)
    if not chunks:
        raise ValueError(f"No chunks were produced from {CORPUS_PATH}")
    write_jsonl(OUTPUT_PATH, chunks)
    print(f"Created {len(chunks)} chunks from {len(documents)} papers: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
