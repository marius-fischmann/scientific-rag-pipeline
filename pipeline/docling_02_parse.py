import json
from pathlib import Path

from corpus_common import DocumentBuilder, PDF_DIR, doc_id_for_pdf, find_doi, heading_level, write_jsonl

RESULTS_DIR = Path("data/interim/docling")
OUTPUT_PATH = Path("data/interim/docling/parsed_documents.jsonl")
TITLE_LABELS = {"title", "section_header"}
TEXT_LABELS = {"caption": "caption", "formula": "formula", "code": "code"}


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
    title_item = next((item for item in text_items if item["label"] in TITLE_LABELS), None)
    builder = DocumentBuilder({
        "title": title_item["text"] if title_item else None,
        "doi": first_page_doi(text_items),
    })
    emitted = set()
    for kind, index in body:
        if kind == "pictures":
            add_captions(builder, data, data["pictures"][index], emitted)
        elif kind == "tables":
            add_captions(builder, data, data["tables"][index], emitted)
            builder.add_text(table_text(data["tables"][index]), "table")
        else:
            item = data["texts"][index]
            if item is title_item or index in emitted:
                continue
            emitted.add(index)
            if item["label"] == "section_header":
                builder.start_section(item["text"], heading_level(item["text"]))
            else:
                builder.add_text(item["text"], TEXT_LABELS.get(item["label"], "text"))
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
