import json
import re
from itertools import combinations
from pathlib import Path


CORPUS_PATH = Path("data/processed/grobid/canonical_corpus.jsonl")
OUTPUT_PATH = Path("data/processed/benchmark_creation/document_links.jsonl")
COUPLING_OUTPUT_PATH = Path("data/processed/benchmark_creation/bibliographic_coupling.jsonl")


def normalize_title(title):
    if not title:
        return None
    return re.sub(r"[^a-z0-9]+", "", title.lower()) or None


def normalize_doi(doi):
    if not doi:
        return None
    return doi.strip().lower() or None


def read_jsonl(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def iter_paragraphs(sections):
    for section in sections:
        yield from section.get("paragraphs", [])
        yield from iter_paragraphs(section.get("subsections", []))


def citation_counts(document):
    counts = {}
    for paragraph in iter_paragraphs(document["sections"]):
        for citation in paragraph.get("citations", []):
            if citation.get("ref_id"):
                counts[citation["ref_id"]] = counts.get(citation["ref_id"], 0) + 1
    return counts


def build_lookup(documents):
    by_doi = {}
    by_title = {}
    for document in documents:
        metadata = document["metadata"]
        doi = normalize_doi(metadata.get("doi"))
        title = normalize_title(metadata.get("title"))
        if doi:
            by_doi.setdefault(doi, document["doc_id"])
        if title:
            by_title.setdefault(title, document["doc_id"])
    return by_doi, by_title


def match_reference(reference, by_doi, by_title):
    doi = normalize_doi(reference.get("doi"))
    if doi in by_doi:
        return by_doi[doi], "doi"
    title = normalize_title(reference.get("title"))
    if title in by_title:
        return by_title[title], "title"
    return None, None


def build_links(documents):
    by_doi, by_title = build_lookup(documents)
    titles = {doc["doc_id"]: doc["metadata"].get("title") for doc in documents}
    links = {}
    for source in documents:
        counts = citation_counts(source)
        for reference in source.get("references", []):
            target_id, match_by = match_reference(reference, by_doi, by_title)
            if target_id is None or target_id == source["doc_id"]:
                continue
            key = (source["doc_id"], target_id)
            link = links.setdefault(key, {
                "source_doc_id": source["doc_id"],
                "source_title": source["metadata"].get("title"),
                "target_doc_id": target_id,
                "target_title": titles[target_id],
                "ref_ids": [],
                "match_by": [],
                "citation_count": 0,
            })
            link["ref_ids"].append(reference["ref_id"])
            if match_by not in link["match_by"]:
                link["match_by"].append(match_by)
            link["citation_count"] += counts.get(reference["ref_id"], 0)
    return sorted(links.values(), key=lambda link: (link["source_doc_id"], link["target_doc_id"]))


def reference_key(reference):
    # Same identity rule as match_reference: DOI first, then normalized title.
    return normalize_doi(reference.get("doi")) or normalize_title(reference.get("title"))


def build_coupling(documents):
    # Bibliographic coupling: two papers that cite the same reference are related, even without a direct link.
    cited_by = {}
    titles = {}
    for document in documents:
        titles[document["doc_id"]] = document["metadata"].get("title")
        for reference in document.get("references", []):
            key = reference_key(reference)
            if key:
                cited_by.setdefault(key, {})[document["doc_id"]] = reference.get("title")
    pairs = {}
    for key, citing in cited_by.items():
        if len(citing) < 2:
            continue
        for first, second in combinations(sorted(citing), 2):
            pair = pairs.setdefault((first, second), {
                "doc_id_a": first,
                "title_a": titles[first],
                "doc_id_b": second,
                "title_b": titles[second],
                "shared_references": [],
            })
            pair["shared_references"].append(citing[first] or key)
    rows = sorted(pairs.values(), key=lambda row: (-len(row["shared_references"]), row["doc_id_a"], row["doc_id_b"]))
    for row in rows:
        row["shared_count"] = len(row["shared_references"])
    return rows


def main():
    documents = read_jsonl(CORPUS_PATH)
    links = build_links(documents)
    write_jsonl(OUTPUT_PATH, links)
    print(f"{len(links)} document links between {len(documents)} documents written to {OUTPUT_PATH}")
    coupling = build_coupling(documents)
    write_jsonl(COUPLING_OUTPUT_PATH, coupling)
    print(f"{len(coupling)} bibliographic coupling pairs written to {COUPLING_OUTPUT_PATH}")


if __name__ == "__main__":
    main()
