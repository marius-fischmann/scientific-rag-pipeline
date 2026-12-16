import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retrieval_pipeline"))

from rag_common import chunk_document  # pyright: ignore[reportMissingImports]


def sample_document():
    return {
        "doc_id": "doc-1",
        "metadata": {
            "title": "A sample paper",
            "year": 2026,
            "doi": "10.0000/example",
        },
        "abstract": " ".join(["abstract"] * 200),
        "sections": [
            {
                "section_id": "s1",
                "title": "Methods",
                "paragraphs": [
                    {
                        "paragraph_id": "p1",
                        "text": "First paragraph.",
                    },
                    {
                        "paragraph_id": "p2",
                        "text": "Second paragraph.",
                    },
                ],
            }
        ],
    }


class ChunkDocumentTest(unittest.TestCase):
    def test_splits_long_abstract_at_word_limit(self):
        chunks = chunk_document(sample_document(), max_words=180)
        abstract_chunks = [
            chunk for chunk in chunks if chunk["section_path"] == "Abstract"
        ]

        self.assertEqual([len(chunk["text"].split()) for chunk in abstract_chunks], [180, 20])

    def test_preserves_section_and_paragraph_metadata(self):
        chunks = chunk_document(sample_document())
        methods_chunk = next(
            chunk for chunk in chunks if chunk["section_path"] == "Methods"
        )

        self.assertEqual(methods_chunk["doc_id"], "doc-1")
        self.assertEqual(methods_chunk["paper_title"], "A sample paper")
        self.assertEqual(methods_chunk["paragraph_ids"], ["p1", "p2"])
        self.assertEqual(methods_chunk["text"], "First paragraph. Second paragraph.")

    def test_chunk_ids_are_stable_and_distinct(self):
        first = chunk_document(sample_document(), max_words=180)
        second = chunk_document(sample_document(), max_words=180)

        self.assertEqual(
            [chunk["chunk_id"] for chunk in first],
            [chunk["chunk_id"] for chunk in second],
        )
        self.assertEqual(len(first), len({chunk["chunk_id"] for chunk in first}))


if __name__ == "__main__":
    unittest.main()
