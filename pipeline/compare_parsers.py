import json
import re
from pathlib import Path
from statistics import mean

from corpus_common import read_jsonl

PARSERS = {
    "grobid": (Path("data/interim/parsed_documents.jsonl"), Path("data/processed/canonical_corpus.jsonl")),
    "docling": (Path("data/interim/docling/parsed_documents.jsonl"), Path("data/processed/docling/canonical_corpus.jsonl")),
    "pymupdf4llm": (Path("data/interim/pymupdf4llm/parsed_documents.jsonl"), Path("data/processed/pymupdf4llm/canonical_corpus.jsonl")),
}
REPORT_PATH = Path("data/interim/logs/parser_comparison.json")
SHORT_PARAGRAPH_WORDS = 5
WORD = re.compile(r"[a-z0-9]+")


def words(text):
    return set(WORD.findall(text.lower()))


def paragraphs(document):
    for section in document["sections"]:
        yield from section["paragraphs"]
        for subsection in section.get("subsections", []):
            yield from subsection["paragraphs"]


def abstract_recall(parsed_abstract, reference_abstract):
    reference = words(reference_abstract)
    if not reference:
        return None
    return len(reference & words(parsed_abstract)) / len(reference)


def summarize(parsed_documents, canonical):
    # Only documents that matched Zotero are compared, so every parser is measured on the same set.
    matched_ids = {entry["doc_id"] for entry in canonical}
    reference = {entry["doc_id"]: entry["abstract"] for entry in canonical if entry["abstract_source"] == "zotero"}
    documents = [document for document in parsed_documents if document["doc_id"] in matched_ids]

    all_paragraphs = [paragraph for document in documents for paragraph in paragraphs(document)]
    lengths = [len(paragraph["text"].split()) for paragraph in all_paragraphs]
    recalls = [
        recall
        for document in documents
        if (recall := abstract_recall(document["abstract"], reference[document["doc_id"]])) is not None
    ]
    formulas = [paragraph for paragraph in all_paragraphs if paragraph["type"] == "formula"]
    captions = [paragraph for paragraph in all_paragraphs if paragraph["type"] == "caption"]
    return {
        "documents": len(documents),
        "sections": sum(len(document["sections"]) for document in documents),
        "subsections": sum(len(section["subsections"]) for document in documents for section in document["sections"]),
        "paragraphs": len(all_paragraphs),
        "words": sum(lengths),
        "mean_paragraph_words": round(mean(lengths), 1) if lengths else 0,
        "short_paragraph_share": round(sum(length < SHORT_PARAGRAPH_WORDS for length in lengths) / len(lengths), 3) if lengths else 0,
        "captions": len(captions),
        "captions_per_document_min": min(sum(p["type"] == "caption" for p in paragraphs(d)) for d in documents) if documents else 0,
        "tables": sum(paragraph["type"] == "table" for paragraph in all_paragraphs),
        "formulas": len(formulas),
        "formulas_empty": sum(not paragraph["text"].strip() for paragraph in formulas),
        "abstract_found": sum(bool(document["abstract"]) for document in documents),
        "abstract_word_recall": round(mean(recalls), 3) if recalls else None,
        "references": sum(len(document["references"]) for document in documents),
    }


def main():
    report = {}
    for name, (parsed_path, canonical_path) in PARSERS.items():
        if not parsed_path.exists() or not canonical_path.exists():
            print(f"{name}: output missing, skipped")
            continue
        report[name] = summarize(read_jsonl(parsed_path), read_jsonl(canonical_path))

    metrics = list(next(iter(report.values())).keys())
    print(f"{'metric':<24}" + "".join(f"{name:>14}" for name in report))
    for metric in metrics:
        print(f"{metric:<24}" + "".join(f"{str(report[name][metric]):>14}" for name in report))

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REPORT_PATH.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(f"written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
