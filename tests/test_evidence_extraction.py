import json
import sys
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError


sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "benchmark_pipeline"),
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evidence_extraction.corpus import CorpusError, count_entity_documents, select_documents  # pyright: ignore[reportMissingImports]
from shared.copilot_cli import CopilotRun  # pyright: ignore[reportMissingImports]
from evidence_extraction.extraction import (  # pyright: ignore[reportMissingImports]
    aggregate_usage,
    extract_document,
    parse_response,
)
from evidence_extraction.models import EvidenceCandidate  # pyright: ignore[reportMissingImports]
from evidence_extraction.validation import validate_candidate  # pyright: ignore[reportMissingImports]


PAPER = {
    "doc_id": "paper-1",
    "metadata": {"title": "Test Paper"},
    "abstract": "The method reduces processing time under controlled conditions.",
    "sections": [
        {
            "section_id": "s1",
            "title": "Results",
            "paragraphs": [
                {
                    "paragraph_id": "p1",
                    "type": "text",
                    "text": (
                        "The proposed method improves throughput by 25% on the "
                        "evaluated workload."
                    ),
                    "citations": [],
                }
            ],
            "subsections": [],
        }
    ],
    "references": [],
}
USAGE = {
    "totalPremiumRequestCost": 1,
    "totalNanoAiu": 100_000_000,
    "aiCreditsStatus": "complete",
    "totalApiDurationMs": 10,
    "modelMetrics": {
        "test-model": {
            "requests": {"count": 1},
            "usage": {
                "inputTokens": 10,
                "outputTokens": 2,
                "cacheReadTokens": 0,
                "cacheWriteTokens": 8,
                "reasoningTokens": 0,
            },
        },
    },
}


def candidate(**overrides):
    values = {
        "evidence_id": "paper-1:e001",
        "paper_id": "paper-1",
        "claim": "The proposed method improves throughput by 25% on the workload.",
        "evidence_type": "experimental_result",
        "supporting_quote": "The proposed method improves throughput by 25% on the evaluated workload.",
        "section": "Results",
        "page": None,
        "paragraph_id": "p1",
        "entities": ["proposed method"],
        "topics": ["throughput"],
        "limitations": ["evaluated workload"],
        "confidence": "high",
        "uncertainty": None,
    }
    values.update(overrides)
    return EvidenceCandidate.model_validate(values)


class CorpusTests(unittest.TestCase):
    def test_select_documents_rejects_duplicate_ids(self):
        with self.assertRaisesRegex(CorpusError, "not unique"):
            select_documents([PAPER, PAPER], ["paper-1"])

    def test_select_documents_preserves_requested_order(self):
        second = {**PAPER, "doc_id": "paper-2"}
        selected = select_documents([PAPER, second], ["paper-2", "paper-1"])
        self.assertEqual([document["doc_id"] for document in selected], ["paper-2", "paper-1"])


class ResponseTests(unittest.TestCase):
    def test_parse_response_accepts_schema(self):
        response = parse_response(json.dumps({
            "evidence_candidates": [candidate().model_dump(mode="json")]
        }))
        self.assertEqual(len(response.evidence_candidates), 1)

    def test_parse_response_accepts_json_code_fence(self):
        payload = json.dumps({
            "evidence_candidates": [candidate().model_dump(mode="json")]
        })
        response = parse_response(f"```json\n{payload}\n```")
        self.assertEqual(len(response.evidence_candidates), 1)

    def test_parse_response_rejects_extra_fields(self):
        payload = candidate().model_dump(mode="json")
        payload["invented"] = True
        with self.assertRaises(ValidationError):
            parse_response(json.dumps({"evidence_candidates": [payload]}))


class FakeCli:
    def __init__(self, responses):
        self.responses = iter(responses)

    def run(self, prompt, model, timeout_seconds):
        del prompt, model, timeout_seconds
        return next(self.responses)


class ExtractionTests(unittest.TestCase):
    def test_invalid_response_is_retried_and_recorded(self):
        valid_response = json.dumps({
            "evidence_candidates": [candidate().model_dump(mode="json")]
        })
        cli = FakeCli([
            CopilotRun(
                stdout="not-json",
                stderr="",
                returncode=0,
                usage=USAGE,
            ),
            CopilotRun(
                stdout=valid_response,
                stderr="",
                returncode=0,
                usage=USAGE,
            ),
        ])
        with tempfile.TemporaryDirectory() as directory:
            result, catalog_rows = extract_document(
                document=PAPER,
                cli=cli,
                cli_version="test-version",
                model="test-model",
                prompt_version="test-prompt",
                prompt_template="{{DOCUMENT_JSON}}",
                timeout_seconds=30,
                retries=1,
                raw_dir=Path(directory),
            )

        self.assertEqual(result.processing.status, "completed")
        self.assertEqual(result.processing.request_count, 2)
        self.assertEqual(result.processing.retry_count, 1)
        self.assertIsNotNone(result.processing.usage)
        assert result.processing.usage is not None
        self.assertEqual(result.processing.usage.request_count, 2)
        self.assertEqual(result.processing.usage.input_tokens, 20)
        self.assertEqual(result.processing.usage.output_tokens, 4)
        self.assertEqual(len(catalog_rows), 1)
        self.assertTrue(result.evidence_candidates[0].validation.passed)

    def test_model_invented_evidence_id_is_replaced(self):
        cli = FakeCli([
            CopilotRun(
                stdout=json.dumps({
                    "evidence_candidates": [
                        candidate(evidence_id="other-doc:e001").model_dump(mode="json")
                    ]
                }),
                stderr="",
                returncode=0,
                usage=USAGE,
            ),
        ])
        with tempfile.TemporaryDirectory() as directory:
            result, catalog_rows = extract_document(
                document=PAPER,
                cli=cli,
                cli_version="test-version",
                model="test-model",
                prompt_version="test-prompt",
                prompt_template="{{DOCUMENT_JSON}}",
                timeout_seconds=30,
                retries=0,
                raw_dir=Path(directory),
            )

        self.assertEqual(result.evidence_candidates[0].evidence.evidence_id, "paper-1:e001")
        self.assertEqual(catalog_rows[0]["evidence_id"], "paper-1:e001")
        self.assertTrue(any("other-doc:e001" in warning for warning in result.processing.warnings))

    def test_usage_is_aggregated_across_attempts(self):
        first = {
            "totalPremiumRequestCost": 1,
            "totalNanoAiu": 100,
            "aiCreditsStatus": "complete",
            "totalApiDurationMs": 20,
            "modelMetrics": {
                "test-model": {
                    "requests": {"count": 1},
                    "usage": {
                        "inputTokens": 30,
                        "outputTokens": 5,
                        "cacheReadTokens": 20,
                        "cacheWriteTokens": 10,
                        "reasoningTokens": 2,
                    },
                },
            },
        }
        second = {
            **first,
            "totalNanoAiu": 200,
            "totalApiDurationMs": 30,
            "modelMetrics": {
                "test-model": {
                    "requests": {"count": 1},
                    "usage": {
                        "inputTokens": 40,
                        "outputTokens": 10,
                        "cacheReadTokens": 25,
                        "cacheWriteTokens": 15,
                        "reasoningTokens": 3,
                    },
                },
            },
        }
        usage = aggregate_usage([first, second])

        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.request_count, 2)
        self.assertEqual(usage.input_tokens, 70)
        self.assertEqual(usage.output_tokens, 15)
        self.assertEqual(usage.total_tokens, 85)
        self.assertEqual(usage.cache_read_tokens, 45)
        self.assertEqual(usage.cache_write_tokens, 25)
        self.assertEqual(usage.reasoning_tokens, 5)
        self.assertEqual(usage.total_nano_aiu, 300)
        self.assertEqual(usage.ai_credits, 0.0000003)
        self.assertEqual(usage.api_duration_ms, 50)


class ValidationTests(unittest.TestCase):
    def test_exact_source_match_passes(self):
        validation = validate_candidate(PAPER, candidate())
        self.assertTrue(validation.passed)
        self.assertTrue(all(check.passed for check in validation.checks))

    def test_nonverbatim_quote_fails(self):
        validation = validate_candidate(
            PAPER,
            candidate(supporting_quote="The method improves throughput by 25%."),
        )
        quote_check = next(
            check for check in validation.checks
            if check.name == "supporting_quote"
        )
        self.assertFalse(validation.passed)
        self.assertFalse(quote_check.passed)

    def test_wrong_section_fails(self):
        validation = validate_candidate(PAPER, candidate(section="Conclusion"))
        section_check = next(
            check for check in validation.checks
            if check.name == "section"
        )
        self.assertFalse(validation.passed)
        self.assertFalse(section_check.passed)

    def test_page_is_rejected_for_grobid_corpus(self):
        validation = validate_candidate(PAPER, candidate(page=3))
        page_check = next(
            check for check in validation.checks
            if check.name == "page"
        )
        self.assertFalse(validation.passed)
        self.assertFalse(page_check.passed)

    def test_abstract_uses_null_paragraph_id(self):
        abstract_candidate = candidate(
            evidence_id="paper-1:e002",
            claim="The method reduces processing time.",
            supporting_quote=PAPER["abstract"],
            section="Abstract",
            paragraph_id=None,
            limitations=["controlled conditions"],
        )
        validation = validate_candidate(PAPER, abstract_candidate)
        self.assertTrue(validation.passed)


class CountEntityDocumentsTest(unittest.TestCase):
    def test_counts_whole_words_case_insensitively(self):
        counts = count_entity_documents(
            ["RDP", "quality trade-offs"],
            ["RDP is used here.", "A xrdpy and RDPs.", "Quality Trade-offs."],
        )
        self.assertEqual(counts, {"RDP": 1, "quality trade-offs": 1})


if __name__ == "__main__":
    unittest.main()

