from pathlib import Path

from corpus_common import merge_corpus

DOCUMENTS_PATH = Path("data/interim/pymupdf4llm/parsed_documents.jsonl")
OUTPUT_PATH = Path("data/processed/pymupdf4llm/canonical_corpus.jsonl")


def main():
    merge_corpus(DOCUMENTS_PATH, OUTPUT_PATH)


if __name__ == "__main__":
    main()
