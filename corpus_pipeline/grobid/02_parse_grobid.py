import json
import re
from pathlib import Path

from corpus_common import PDF_DIR, doc_id_for_pdf, write_jsonl

RESULTS_DIR = Path("data/interim/corpus_pipeline/grobid")
OUTPUT_PATH = Path("data/interim/corpus_pipeline/grobid/parsed_documents.jsonl")
MANUAL_FIXES_PATH = Path("data/raw/manual/grobid_fixes.json")
MANUAL_FIXES_LOG_PATH = Path("data/interim/corpus_pipeline/grobid/logs/manual_fixes.log")
# Section headers that hold boilerplate, acknowledgements, or biographies; their paragraphs are dropped too.
JUNK_SECTION = re.compile(
    r"^(ACM Reference Format|CCS Concepts|To cite this version|HAL Id|acknowledg|biograph|references$)",
    re.IGNORECASE,
)

FOOTNOTE_TOKEN = re.compile(r"foot_\d+")
FOOTNOTE_NUMBER = re.compile(r"(?P<word>[A-Za-z]+)\s\d{1,2}\s+(?=[).,;])")
NUMBER_REFERENCE_WORDS = {"Table", "Figure", "Fig", "Section", "Sec", "Eq", "Algorithm", "Step"}
SPACE_BEFORE_PUNCTUATION = re.compile(r"\s+([,.;:)])")
DROP_CAP = re.compile(r"^([A-Z]) ([A-Z]{2,})\b")
ROMAN_HEADING = re.compile(r"^[IVX]+\.\s")
LETTER_HEADING = re.compile(r"^[A-Z]\.\s")
# A bare number such as "4.1.3" is a heading that GROBID could not title, so it still counts as numbered.
NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.?(\s|$)")
# Captions are "Table 2." or "Figure 3:" followed by text; running sentences like "Figure 1 illustrates" do not match.
CAPTION_START = re.compile(r"^(Table|Figure|Fig\.)\s*\d+[.:]\s")
LIST_MARKER = re.compile(r"^(?:[•▪■–-]|o)\s+")
FIGURE_MENTION = re.compile(r"\b(Figure|Fig\.|Table)\s*(\d+)\b")
OPENING_BRACKET_SPACE = re.compile(r"\(\s+")
BIBLIOGRAPHY_REF_TYPE = "bibr"
# GROBID writes "nnnn" in place of digits it could not read, e.g. "10.1145/nnnnnnn.nnnnnnn".
GROBID_DOI_PLACEHOLDER = re.compile(r"n{4,}")


def remove_footnote_tokens(text):
    return FOOTNOTE_TOKEN.sub("", text)


def remove_footnote_numbers(text):
    def _strip(match):
        if match.group("word") in NUMBER_REFERENCE_WORDS:
            return match.group(0)
        return match.group("word")

    return FOOTNOTE_NUMBER.sub(_strip, text)


def fix_drop_cap(text):
    return DROP_CAP.sub(lambda m: m.group(1) + m.group(2), text)


def normalize_whitespace(text):
    text = SPACE_BEFORE_PUNCTUATION.sub(r"\1", text)
    text = OPENING_BRACKET_SPACE.sub("(", text)
    return " ".join(text.split())


def paragraph_type(block, text):
    if block.get("type") == "formula":
        return "formula"
    if CAPTION_START.match(text):
        return "caption"
    return "text"


def new_section(title):
    return {"section_id": None, "title": title, "paragraphs": [], "subsections": []}


def heading_level(title):
    # Numbering decides the depth: "2" is a section, "2.1" a subsection. Letter headings ("B. ...") are subsections.
    numbered = NUMBERED_HEADING.match(title)
    if numbered:
        return numbered.group(1).count(".") + 1
    if LETTER_HEADING.match(title) and not ROMAN_HEADING.match(title):
        return 2
    return 1


def open_heading(sections, heading):
    if not heading:
        return
    if heading_level(heading) > 1:
        if not sections:
            sections.append(new_section(None))
        sections[-1]["subsections"].append({"title": heading, "paragraphs": []})
    else:
        sections.append(new_section(heading))


def figure_key(kind, number):
    return ("table" if kind == "Table" else "figure", number)


def build_pending_captions(figures):
    # GROBID's figures_and_tables holds the captions; they are placed in the body where the figure is first mentioned.
    pending = {}
    for entry in figures:
        text = normalize_whitespace(entry.get("desc") or "")
        label = str(entry.get("label") or "")
        if text and label:
            pending[(entry["type"], label)] = {"paragraph_id": entry["id"], "text": text}
    return pending


def caption_paragraph(entry):
    return {"paragraph_id": entry["paragraph_id"], "type": "caption", "text": entry["text"], "citations": []}


def place_mentioned_captions(sections, text, pending):
    for match in FIGURE_MENTION.finditer(text):
        entry = pending.pop(figure_key(match.group(1), match.group(2)), None)
        if entry:
            append_paragraph(sections, caption_paragraph(entry))


def append_paragraph(sections, paragraph):
    if not sections:
        sections.append(new_section(None))
    section = sections[-1]
    target = section["subsections"][-1] if section["subsections"] else section
    target["paragraphs"].append(paragraph)


def assign_section_ids(sections):
    for index, section in enumerate(sections, start=1):
        section["section_id"] = f"s{index}"


def normalize_authors(authors):
    if isinstance(authors, str):
        authors = [authors]
    return [" ".join(author.split()) for author in authors or [] if author.strip()]


def normalize_doi(doi):
    if not doi or GROBID_DOI_PLACEHOLDER.search(doi):
        return None
    return doi


def build_references(data):
    references = []
    for entry in data.get("references", []):
        references.append({
            # GROBID's "target" is the bibliography id that body citations point to ("#b1").
            "ref_id": entry.get("target") or None,
            "raw_reference": entry.get("raw_reference"),
            "title": entry.get("title"),
            "authors": normalize_authors(entry.get("authors")),
            "year": entry.get("year"),
            "doi": normalize_doi(entry.get("doi")),
        })
    return references


def build_citations(block, known_ref_ids):
    citations = []
    for ref in block.get("refs", []):
        if ref.get("type") != BIBLIOGRAPHY_REF_TYPE:
            continue
        # GROBID leaves the target empty when it could not link a marker, so the marker text is kept without an id.
        target = ref.get("target", "").lstrip("#")
        citations.append({"text": ref["text"], "ref_id": target if target in known_ref_ids else None})
    return citations


def build_document(data, doc_id, source_file):
    biblio = data.get("biblio", {})
    sections = []
    abstract_parts = []
    references = build_references(data)
    known_ref_ids = {reference["ref_id"] for reference in references if reference["ref_id"]}
    pending = build_pending_captions(data.get("figures_and_tables", []))

    blocks = [(block, True) for block in biblio.get("abstract", [])]
    blocks += [(block, False) for block in data.get("body_text", [])]

    current_head = None
    for block, is_abstract in blocks:
        text = block["text"]

        # GROBID appends footnote link tokens such as "foot_1" to words.
        text = remove_footnote_tokens(text)
        text = remove_footnote_numbers(text)
        # GROBID separates the first letter of drop caps ("T HE" -> "THE").
        text = fix_drop_cap(text)
        text = normalize_whitespace(text)
        # Bullet glyphs become list text without a marker; blocks with no letters or digits (e.g. "•", ")") are dropped.
        text = LIST_MARKER.sub("", text)
        if not re.search(r"\w", text):
            continue

        if is_abstract:
            abstract_parts.append(text)
            continue

        # head_section mixes section and subsection levels, so only open a new heading when it changes.
        head = block.get("head_section")
        if JUNK_SECTION.match(head or ""):
            continue
        if head != current_head:
            open_heading(sections, head)
            current_head = head
        paragraph = {
            "paragraph_id": block["id"],
            "type": paragraph_type(block, text),
            "text": text,
            "citations": build_citations(block, known_ref_ids),
        }
        append_paragraph(sections, paragraph)
        # A caption already in the body must not be emitted a second time from figures_and_tables.
        if paragraph["type"] == "caption":
            first_mention = FIGURE_MENTION.match(text)
            if first_mention:
                pending.pop(figure_key(first_mention.group(1), first_mention.group(2)), None)
        else:
            place_mentioned_captions(sections, text, pending)

    for entry in pending.values():
        append_paragraph(sections, caption_paragraph(entry))

    assign_section_ids(sections)
    return {
        "doc_id": doc_id,
        "source_file": source_file,
        "parser_metadata": {
            "title": biblio.get("title"),
            "authors": biblio.get("authors", []),
            "year": biblio.get("publication_year"),
            "doi": normalize_doi(biblio.get("doi")),
        },
        "abstract": " ".join(abstract_parts),
        "sections": sections,
        "references": references,
    }


def paragraph_lists(document):
    for section in document["sections"]:
        yield section["paragraphs"]
        for subsection in section["subsections"]:
            yield subsection["paragraphs"]


def apply_manual_fixes(document, fixes):
    # Fixes address paragraphs by paragraph_id, so a fix cannot silently hit a different paragraph; "replace" changes one exact substring, "drop" removes the paragraph.
    paragraphs_by_id = {p["paragraph_id"]: p for paragraphs in paragraph_lists(document) for p in paragraphs}
    applied, errors = [], []
    to_drop = set()
    for fix in fixes:
        # Only reviewed fixes are applied; proposed or rejected entries must never change the corpus.
        if fix.get("status") != "accepted":
            continue
        paragraph = paragraphs_by_id.get(fix["paragraph_id"])
        if paragraph is None:
            errors.append(f"{fix['paragraph_id']}: paragraph not found")
            continue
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
