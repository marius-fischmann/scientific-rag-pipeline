import csv
import hashlib
import json
import re
import uuid
from pathlib import Path

PDF_DIR = Path("data/raw/pdfs")
ZOTERO_PATH = Path("data/raw/zotero/zotero_corpus.csv")
# Same namespace as the GROBID parse step, so doc_ids match across all parsers.
DOC_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/marius-fischmann/scientific-rag-pipeline")

DOI_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:)", re.IGNORECASE)
DOI_IN_TEXT = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)
ABSTRACT_HEADING = re.compile(r"^abstract\W*$", re.IGNORECASE)
ABSTRACT_PREFIX = re.compile(r"^abstract\b\s*[-—–:.]*\s*", re.IGNORECASE)
KEYWORDS_PREFIX = re.compile(r"^(keywords|index terms)\b", re.IGNORECASE)
CAPTION_START = re.compile(r"^(Table|Figure|Fig\.)\s*\d+[.:]\s")
ROMAN_HEADING = re.compile(r"^[IVX]+\.\s")
LETTER_HEADING = re.compile(r"^[A-Z]\.\s")
NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.?\s")


def heading_level(title):
    # Numbering decides the depth: "2" is a chapter, "2.1" a subsection. Letter headings ("A. ...") are subsections.
    numbered = NUMBERED_HEADING.match(title)
    if numbered:
        return numbered.group(1).count(".") + 1
    if LETTER_HEADING.match(title):
        return 2
    return 1



def normalize_whitespace(text):
    return " ".join(text.split())


def find_doi(text):
    match = DOI_IN_TEXT.search(text)
    # Trailing sentence punctuation is not part of the DOI.
    return match.group(0).rstrip(".,;:)]") if match else None


def doc_id_for_pdf(pdf_path):
    content_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    return str(uuid.uuid5(DOC_ID_NAMESPACE, content_hash))


def paragraph_id_for(doc_id, index):
    return "p_" + hashlib.sha1(f"{doc_id}:{index}".encode("utf-8")).hexdigest()[:8]


class DocumentBuilder:
    # Every parser produces this structure; parsers only differ in how they find headings and text.
    # Text before the first heading (title, authors, affiliations) is dropped, as it is not body content.

    def __init__(self, parser_metadata):
        self.parser_metadata = parser_metadata
        self.sections = []
        self.abstract_parts = []
        self.in_abstract = False
        self.target = None

    def start_section(self, title, level=1):
        if ABSTRACT_HEADING.match(title):
            self.in_abstract = True
            return
        if KEYWORDS_PREFIX.match(title):
            self.in_abstract = False
            return
        self.in_abstract = False
        if level > 1:
            if not self.sections:
                self.sections.append({"section_id": None, "title": None, "paragraphs": [], "subsections": []})
            self.target = {"title": title, "paragraphs": []}
            self.sections[-1]["subsections"].append(self.target)
        else:
            self.target = {"section_id": None, "title": title, "paragraphs": [], "subsections": []}
            self.sections.append(self.target)

    def add_text(self, text, paragraph_type="text"):
        text = normalize_whitespace(text)
        if not text:
            return
        if KEYWORDS_PREFIX.match(text):
            self.in_abstract = False
            return
        if not self.sections and ABSTRACT_PREFIX.match(text):
            self.in_abstract = True
            text = normalize_whitespace(ABSTRACT_PREFIX.sub("", text, count=1))
        if self.in_abstract:
            if text:
                self.abstract_parts.append(text)
            return
        if not self.sections:
            return
        self.target["paragraphs"].append({"paragraph_id": None, "type": paragraph_type, "text": text, "citations": []})

    def build(self, doc_id, source_file):
        paragraph_index = 0
        for section_index, section in enumerate(self.sections, start=1):
            section["section_id"] = f"s{section_index}"
            for paragraph in section["paragraphs"] + [p for sub in section["subsections"] for p in sub["paragraphs"]]:
                paragraph_index += 1
                paragraph["paragraph_id"] = paragraph_id_for(doc_id, paragraph_index)
        return {
            "doc_id": doc_id,
            "source_file": source_file,
            "parser_metadata": self.parser_metadata,
            "abstract": " ".join(self.abstract_parts),
            "sections": self.sections,
            "references": [],
        }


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
    # Zotero is the source; the parser only fills the fields that Zotero leaves empty.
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
        # The Zotero abstract is the source; fall back to the parsed abstract if it is missing.
        zotero_abstract = row["Abstract Note"].strip()
        corpus.append({
            "doc_id": document["doc_id"],
            "metadata": merged_metadata(row, document["parser_metadata"]),
            "abstract": zotero_abstract or document["abstract"],
            "abstract_source": "zotero" if zotero_abstract else "parser",
            "sections": document["sections"],
            "references": document["references"],
        })

    write_jsonl(output_path, corpus)
    print(f"{len(corpus)} of {len(documents)} documents matched, written to {output_path}")
    for doc_id, reason in unmatched:
        print(f"  unmatched: {doc_id[:60]} ({reason})")
