import json
import re
from collections import defaultdict
from pathlib import Path

from corpus_common import DocumentBuilder, PDF_DIR, doc_id_for_pdf, find_doi, heading_level, write_jsonl

RESULTS_DIR = Path("data/interim/corpus_pipeline/docling")
OUTPUT_PATH = Path("data/interim/corpus_pipeline/docling/parsed_documents.jsonl")
MANUAL_FIXES_PATH = Path("data/raw/manual/docling_fixes.json")
MANUAL_FIXES_LOG_PATH = Path("data/interim/corpus_pipeline/docling/logs/manual_fixes.log")
TEXT_LABELS = {"caption": "caption", "formula": "formula", "code": "code"}
# Front matter (title, authors, affiliations, abstract) ends at the first numbered, roman, or "Introduction" heading.
BODY_HEADING = re.compile(r"^(\d+(\.\d+)*\.?|[IVX]+\.)\s|^introduction\b", re.IGNORECASE)
# Section headers that hold boilerplate, acknowledgements, biographies, or the bibliography; their paragraphs are dropped too.
JUNK_SECTION = re.compile(
    r"^(ACM Reference Format|CCS Concepts|To cite this version|HAL Id|acknowledg|biograph|references$)",
    re.IGNORECASE,
)
# A paragraph that is only a footnote number and a URL, e.g. "1 https://www.3gpp.org/".
URL_ONLY = re.compile(r"^\s*\d*\s*https?://\S+\s*$")
# Line-break hyphenation inside a word, e.g. "Real- Time" from a column break.
HYPHEN_BREAK = re.compile(r"(\w)- (\w)")
# Text repeated on this many pages is a running header or footer that Docling did not mark as furniture.
REPEATED_ACROSS_PAGES = 3
REPEATED_MAX_WORDS = 20


def resolve(data, ref):
    kind, _, index = ref["$ref"][len("#/"):].partition("/")
    return kind, int(index)


def iter_body(data, children):
    # Docling's body is a tree of references; furniture (running headers and footers) is not part of it.
    for child in children:
        kind, index = resolve(data, child)
        if kind == "groups":
            yield from iter_body(data, data["groups"][index]["children"])
        elif kind in ("texts", "pictures", "tables"):
            yield kind, index


def page_of(item):
    return (item.get("prov") or [{}])[0].get("page_no")


def normalize_text(text):
    return " ".join(text.split()).lower()


def repeated_texts(data):
    pages = defaultdict(set)
    for item in data["texts"]:
        pages[normalize_text(item["text"])].add(page_of(item))
    return {
        text for text, found_on in pages.items()
        if len(found_on) >= REPEATED_ACROSS_PAGES and len(text.split()) <= REPEATED_MAX_WORDS
    }


def body_start(data, body):
    for position, (kind, index) in enumerate(body):
        if kind == "texts":
            item = data["texts"][index]
            if item["label"] == "section_header" and BODY_HEADING.match(item["text"]):
                return position
    return 0


def filter_body(data, body, start):
    repeated = repeated_texts(data)
    kept = []
    skipping = False
    for position, (kind, index) in enumerate(body):
        if position < start:
            continue
        if kind == "texts":
            item = data["texts"][index]
            if item["label"] == "section_header":
                skipping = bool(JUNK_SECTION.match(item["text"]))
                if skipping:
                    continue
            elif skipping or normalize_text(item["text"]) in repeated or URL_ONLY.match(item["text"]):
                continue
        elif skipping:
            continue
        kept.append((kind, index))
    return kept


def find_title(data, front_matter):
    front_texts = [data["texts"][index] for kind, index in front_matter if kind == "texts"]
    title = next((item for item in front_texts if item["label"] == "title"), None)
    return title or next(
        (item for item in front_texts if item["label"] == "section_header" and not JUNK_SECTION.match(item["text"])),
        None,
    )


def table_text(table):
    rows = table["data"]["grid"]
    return "\n".join(" | ".join(cell["text"].strip() for cell in row) for row in rows)


def add_captions(builder, data, element, emitted):
    # Captions hang off pictures and tables, not off the body tree, so they are emitted where the figure sits.
    for ref in element.get("captions", []):
        kind, index = resolve(data, ref)
        if kind == "texts" and index not in emitted:
            emitted.add(index)
            builder.add_text(data["texts"][index]["text"], "caption")


def first_page_doi(items):
    for item in items:
        prov = item.get("prov") or [{}]
        if prov[0].get("page_no") == 1:
            doi = find_doi(item["text"])
            if doi:
                return doi
    return None


def build_document(data, doc_id, source_file):
    body = list(iter_body(data, data["body"]["children"]))
    text_items = [data["texts"][index] for kind, index in body if kind == "texts"]
    start = body_start(data, body)
    title_item = find_title(data, body[:start])
    builder = DocumentBuilder({
        "title": title_item["text"] if title_item else None,
        "doi": first_page_doi(text_items),
    })
    emitted = set()
    for kind, index in filter_body(data, body, start):
        if kind == "pictures":
            add_captions(builder, data, data["pictures"][index], emitted)
        elif kind == "tables":
            add_captions(builder, data, data["tables"][index], emitted)
            builder.add_text(table_text(data["tables"][index]), "table")
        else:
            item = data["texts"][index]
            if index in emitted:
                continue
            emitted.add(index)
            if item["label"] == "section_header":
                builder.start_section(item["text"], heading_level(item["text"]))
            else:
                text = item["text"]
                if item["label"] not in ("formula", "code"):
                    text = HYPHEN_BREAK.sub(r"\1\2", text)
                builder.add_text(text, TEXT_LABELS.get(item["label"], "text"))
    return builder.build(doc_id, source_file)


def paragraph_lists(document):
    for section in document["sections"]:
        yield section["paragraphs"]
        for subsection in section["subsections"]:
            yield subsection["paragraphs"]


def apply_manual_fixes(document, fixes):
    # Fixes address paragraphs by paragraph_id, so a fix cannot silently hit a different paragraph; "replace" changes one exact substring, "drop" removes the paragraph.
    paragraphs_by_id = {p["paragraph_id"]: (paragraphs, p) for paragraphs in paragraph_lists(document) for p in paragraphs}
    applied, errors = [], []
    to_drop = set()
    for fix in fixes:
        # Only reviewed fixes are applied; proposed or rejected entries must never change the corpus.
        if fix.get("status") != "accepted":
            continue
        target = paragraphs_by_id.get(fix["paragraph_id"])
        if target is None:
            errors.append(f"{fix['paragraph_id']}: paragraph not found")
            continue
        _, paragraph = target
        if fix["action"] == "drop":
            to_drop.add(fix["paragraph_id"])
        elif fix["old"] not in paragraph["text"]:
            errors.append(f"{fix['paragraph_id']}: text '{fix['old'][:40]}' not found")
            continue
        else:
            paragraph["text"] = paragraph["text"].replace(fix["old"], fix["new"], 1)
        applied.append(fix)
    for paragraphs in paragraph_lists(document):
        paragraphs[:] = [p for p in paragraphs if p["paragraph_id"] not in to_drop]
    return document, applied, errors


def load_manual_fixes():
    if not MANUAL_FIXES_PATH.exists():
        return {}
    with MANUAL_FIXES_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def main():
    fixes = load_manual_fixes()
    documents, log_lines, errors = [], [], []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        pdf_path = PDF_DIR / f"{path.stem}.pdf"
        document = build_document(data, doc_id_for_pdf(pdf_path), pdf_path.name)
        document, applied, doc_errors = apply_manual_fixes(document, fixes.get(pdf_path.name, []))
        documents.append(document)
        log_lines += [f"{pdf_path.name}\t{fix['paragraph_id']}\t{fix['action']}\t{fix.get('source', '')}\t{fix.get('reason', '')}" for fix in applied]
        errors += [f"{pdf_path.name}\t{error}" for error in doc_errors]

    write_jsonl(OUTPUT_PATH, documents)
    MANUAL_FIXES_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANUAL_FIXES_LOG_PATH.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print(f"{len(documents)} documents written to {OUTPUT_PATH}")
    print(f"{len(log_lines)} fixes applied, log in {MANUAL_FIXES_LOG_PATH}")
    for error in errors:
        print(f"  FAILED: {error}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
