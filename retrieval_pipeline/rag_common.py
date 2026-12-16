import json
from hashlib import sha256
from pathlib import Path


MAX_CHUNK_WORDS = 180


def read_jsonl(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def normalize_text(text):
    return " ".join((text or "").split())


def split_words(text, max_words):
    words = text.split()
    for index in range(0, len(words), max_words):
        yield " ".join(words[index:index + max_words])


def flush_chunk(document, section_path, texts, paragraph_ids):
    metadata = document.get("metadata", {})
    text = " ".join(texts)
    section_name = " > ".join(section_path) or "Document"
    identity = f"{document['doc_id']}\0{section_name}\0{text}"
    return {
        "chunk_id": f"{document['doc_id']}:{sha256(identity.encode()).hexdigest()[:12]}",
        "doc_id": document["doc_id"],
        "paper_title": metadata.get("title") or "",
        "paper_year": metadata.get("year") or 0,
        "paper_doi": metadata.get("doi") or "",
        "section_path": section_name,
        "paragraph_ids": paragraph_ids,
        "text": text,
    }


def chunk_paragraphs(document, section_path, paragraphs, max_words):
    chunks = []
    texts = []
    paragraph_ids = []
    word_count = 0

    def flush():
        nonlocal texts, paragraph_ids, word_count
        if not texts:
            return
        chunks.append(flush_chunk(document, section_path, texts, paragraph_ids))
        texts = []
        paragraph_ids = []
        word_count = 0

    for paragraph in paragraphs:
        text = normalize_text(paragraph.get("text"))
        if not text:
            continue
        paragraph_id = str(paragraph.get("paragraph_id") or "")
        for fragment in split_words(text, max_words):
            fragment_count = len(fragment.split())
            if texts and word_count + fragment_count > max_words:
                flush()
            texts.append(fragment)
            if paragraph_id and paragraph_id not in paragraph_ids:
                paragraph_ids.append(paragraph_id)
            word_count += fragment_count
    flush()
    return chunks


def chunk_document(document, max_words=MAX_CHUNK_WORDS):
    chunks = []
    abstract = normalize_text(document.get("abstract"))
    if abstract:
        for fragment in split_words(abstract, max_words):
            chunks.append(flush_chunk(document, ["Abstract"], [fragment], []))

    def visit(sections, parent_path):
        for section in sections:
            title = normalize_text(section.get("title"))
            section_path = [*parent_path, title] if title else parent_path
            section_chunks = chunk_paragraphs(
                document,
                section_path,
                section.get("paragraphs", []),
                max_words,
            )
            chunks.extend(section_chunks)
            visit(section.get("subsections", []), section_path)

    visit(document.get("sections", []), [])
    return chunks
