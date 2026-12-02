import json
import re
from pathlib import Path

from corpus_common import DocumentBuilder, PDF_DIR, doc_id_for_pdf, find_doi, normalize_title, write_jsonl

RESULTS_DIR = Path("data/interim/pymupdf4llm")
OUTPUT_PATH = Path("data/interim/pymupdf4llm/parsed_documents.jsonl")
HEADING = re.compile(r"^#{1,6}\s+(.*)$")
LIST_MARKER = re.compile(r"^(?:[-*•]\s+)")
CAPTION_START = re.compile(r"^(Table|Figure|Fig\.)\s*\d+[.:]\s")
EMPHASIS = "*_ "


def clean_emphasis(text):
    return text.strip(EMPHASIS)


def markdown_blocks(markdown):
    # Blocks are separated by blank lines; each block is one heading, table, image, or paragraph.
    return [block.strip() for block in re.split(r"\n\s*\n", markdown) if block.strip()]


def first_heading(markdown):
    for line in markdown.splitlines():
        match = HEADING.match(line)
        if match:
            return clean_emphasis(match.group(1))
    return None


def build_document(data, doc_id, source_file):
    full_markdown = "\n\n".join(page["markdown"] for page in data["pages"])
    first_page = data["pages"][0]["markdown"] if data["pages"] else ""
    title = data["pdf_metadata"].get("title") or first_heading(full_markdown)
    builder = DocumentBuilder({"title": title, "doi": find_doi(first_page)})
    title_key = normalize_title(title)

    for block in markdown_blocks(full_markdown):
        if block.startswith("|") or block.startswith("!["):
            continue
        heading = HEADING.match(block)
        if heading and "\n" not in block:
            text = clean_emphasis(heading.group(1))
            # The title is repeated as a heading in many papers; it is not a section.
            if normalize_title(text) != title_key:
                builder.start_section(text)
            continue
        text = " ".join(LIST_MARKER.sub("", line) for line in block.splitlines())
        text = clean_emphasis(text)
        paragraph_type = "caption" if CAPTION_START.match(text) else "text"
        builder.add_text(text, paragraph_type)
    return builder.build(doc_id, source_file)


def main():
    documents = []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        pdf_path = PDF_DIR / f"{path.stem}.pdf"
        documents.append(build_document(data, doc_id_for_pdf(pdf_path), pdf_path.name))

    write_jsonl(OUTPUT_PATH, documents)
    print(f"{len(documents)} documents written to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
