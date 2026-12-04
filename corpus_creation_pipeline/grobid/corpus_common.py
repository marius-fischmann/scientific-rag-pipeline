import csv
import hashlib
import json
import re
import uuid
from pathlib import Path

PDF_DIR = Path("data/raw/korpus_paper_pdfs_full")
ZOTERO_PATH = Path("data/raw/zotero/zotero_corpus.csv")
# Same namespace as the Docling variant, so a PDF gets the same doc_id in both variants.
DOC_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/marius-fischmann/scientific-rag-pipeline")

DOI_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:)", re.IGNORECASE)


def doc_id_for_pdf(pdf_path):
    content_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    return str(uuid.uuid5(DOC_ID_NAMESPACE, content_hash))


def read_jsonl(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def normalize_doi(doi):
    # DOIs appear in different spellings (case, prefix), so normalize them before comparing.
    if not doi:
        return None
    return DOI_PREFIX.sub("", doi.strip()).lower()


def normalize_title(title):
    # Compare titles regardless of case, punctuation, and whitespace.
    if not title:
        return None
    return re.sub(r"[^a-z0-9]+", "", title.lower()) or None


def clean_name(name):
    return " ".join(name.split())


def format_author(author):
    # The Zotero CSV writes "Last, First"; corporate authors have no comma.
    family, _, given = author.partition(", ")
    family, given = clean_name(family), clean_name(given)
    return f"{given} {family}" if given else family


def format_authors(field):
    return [format_author(author) for author in field.split(";") if author.strip()]


def zotero_metadata(row):
    year = row["Publication Year"].strip()
    return {
        "zotero_id": row["Key"],
        "title": row["Title"],
        "authors": format_authors(row["Author"]),
        "year": int(year) if year.isdigit() else None,
        "doi": row["DOI"] or None,
        "venue": row["Publication Title"] or None,
        "type": row["Item Type"],
    }


def merged_metadata(row, parsed):
    # Zotero is the source; GROBID only fills the fields that Zotero leaves empty.
    metadata = zotero_metadata(row)
    fallback = {"title": parsed.get("title") or None, "doi": parsed.get("doi") or None}
    for key, value in fallback.items():
        if not metadata[key]:
            metadata[key] = value
    return metadata


def build_indexes(rows):
    by_doi = {}
    by_title = {}
    for row in rows:
        doi = normalize_doi(row["DOI"])
        if doi:
            by_doi.setdefault(doi, []).append(row)
        title = normalize_title(row["Title"])
        if title:
            by_title.setdefault(title, []).append(row)
    return by_doi, by_title


def match_item(parsed, by_doi, by_title):
    # Match by DOI first; fall back to the title only if there is no DOI or it does not match.
    lookups = (
        (normalize_doi(parsed.get("doi")), by_doi),
        (normalize_title(parsed.get("title")), by_title),
    )
    for key, index in lookups:
        candidates = index.get(key, []) if key else []
        if len(candidates) == 1:
            return candidates[0], None
        if len(candidates) > 1:
            return None, f"ambiguous ({len(candidates)} matches)"
    return None, "no match by DOI or title"


def merge_corpus(documents_path, output_path):
    documents = read_jsonl(documents_path)
    # utf-8-sig because the Zotero CSV is written with a BOM.
    with ZOTERO_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    by_doi, by_title = build_indexes(rows)
    corpus = []
    unmatched = []
    for document in documents:
        row, reason = match_item(document["parser_metadata"], by_doi, by_title)
        if row is None:
            unmatched.append((document["doc_id"], reason))
            continue
        # The Zotero abstract is the source; fall back to the GROBID abstract if it is missing.
        zotero_abstract = row["Abstract Note"].strip()
        corpus.append({
            "doc_id": document["doc_id"],
            "metadata": merged_metadata(row, document["parser_metadata"]),
            "abstract": zotero_abstract or document["abstract"],
            "abstract_source": "zotero" if zotero_abstract else "grobid",
            "sections": document["sections"],
            "references": document["references"],
        })

    write_jsonl(output_path, corpus)
    print(f"{len(corpus)} of {len(documents)} documents matched, written to {output_path}")
    for doc_id, reason in unmatched:
        print(f"  unmatched: {doc_id[:60]} ({reason})")
