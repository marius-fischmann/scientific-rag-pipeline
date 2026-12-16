import hashlib
import json
import re
from pathlib import Path
from typing import Iterable, Iterator


class CorpusError(ValueError):
    pass


def read_corpus(path: Path) -> list[dict]:
    documents = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise CorpusError(f"{path}:{line_number}: invalid JSON: {error.msg}") from error
            if not isinstance(document, dict):
                raise CorpusError(f"{path}:{line_number}: expected a JSON object")
            documents.append(document)
    return documents


def select_documents(documents: list[dict], document_ids: list[str]) -> list[dict]:
    by_id: dict[str, list[dict]] = {}
    for document in documents:
        doc_id = document.get("doc_id")
        if isinstance(doc_id, str):
            by_id.setdefault(doc_id, []).append(document)

    selected = []
    for document_id in document_ids:
        matches = by_id.get(document_id, [])
        if not matches:
            raise CorpusError(f"Document ID not found in corpus: {document_id}")
        if len(matches) != 1:
            raise CorpusError(
                f"Document ID is not unique in corpus: {document_id} "
                f"({len(matches)} records)"
            )
        selected.append(matches[0])
    return selected


def document_hash(document: dict) -> str:
    serialized = json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def iter_source_paragraphs(document: dict) -> Iterator[dict]:
    if document.get("abstract"):
        yield {
            "paragraph_id": None,
            "type": "text",
            "text": document["abstract"],
            "section": "Abstract",
        }

    def visit(sections: list[dict], parent_titles: list[str]):
        for section in sections:
            title = str(section.get("title") or "").strip()
            path = [*parent_titles, title] if title else parent_titles
            section_name = " > ".join(path) or "Document"
            for paragraph in section.get("paragraphs", []):
                yield {
                    "paragraph_id": paragraph.get("paragraph_id"),
                    "type": paragraph.get("type"),
                    "text": paragraph.get("text", ""),
                    "section": section_name,
                }
            yield from visit(section.get("subsections", []), path)

    yield from visit(document.get("sections", []), [])


def build_prompt_document(document: dict) -> dict:
    sections = {}
    for paragraph in iter_source_paragraphs(document):
        sections.setdefault(paragraph["section"], []).append({
            "paragraph_id": paragraph["paragraph_id"],
            "type": paragraph["type"],
            "text": paragraph["text"],
        })
    return {
        "doc_id": document["doc_id"],
        "metadata": document.get("metadata", {}),
        "sections": [
            {"section": section, "paragraphs": paragraphs}
            for section, paragraphs in sections.items()
        ],
    }


def document_full_text(document: dict) -> str:
    return " ".join(
        paragraph["text"] or ""
        for paragraph in iter_source_paragraphs(document)
    )


def count_entity_documents(
    entities: Iterable[str],
    corpus_texts: list[str],
) -> dict[str, int]:
    # Word boundaries stop short anchors such as "RDP" from matching inside other words.
    counts = {}
    for entity in set(entities):
        pattern = re.compile(
            r"(?<!\w)" + re.escape(entity) + r"(?!\w)",
            re.IGNORECASE,
        )
        counts[entity] = sum(1 for text in corpus_texts if pattern.search(text))
    return counts

