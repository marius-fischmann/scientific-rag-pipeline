import importlib.util
import json
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

_SPEC = importlib.util.spec_from_file_location(
    "compose_queries",
    REPO_ROOT / "benchmark_pipeline" / "03_compose_queries.py",
)
compose_queries = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(compose_queries)


class SharedEntitiesTest(unittest.TestCase):
    def test_entity_in_both_papers_is_an_anchor(self):
        evidence_a = {"entities": ["Kubeflow"]}
        evidence_b = {"entities": ["Kubeflow"]}
        anchors = compose_queries.shared_entities(
            evidence_a, evidence_b,
            "we deploy kubeflow pipelines.", "kubeflow runs on kubernetes.",
        )
        self.assertEqual(anchors, ["kubeflow"])

    def test_entity_in_one_paper_only_is_rejected(self):
        evidence_a = {"entities": ["Kubernetes GPU detection", "Celery"]}
        evidence_b = {"entities": ["NVIDIA device plugin"]}
        anchors = compose_queries.shared_entities(
            evidence_a, evidence_b,
            "celery workers schedule jobs on kubernetes.",
            "the nvidia device plugin exposes gpus.",
        )
        self.assertEqual(anchors, [])

    def test_match_requires_word_boundaries(self):
        evidence_a = {"entities": ["Spark"]}
        evidence_b = {"entities": ["Spark"]}
        anchors = compose_queries.shared_entities(
            evidence_a, evidence_b,
            "sparkline charts", "apache spark jobs",
        )
        self.assertEqual(anchors, [])


class PaperTextTest(unittest.TestCase):
    def test_collects_abstract_and_nested_subsection_paragraphs(self):
        document = {
            "abstract": "Abstract about Zeki.",
            "sections": [{
                "paragraphs": [{"text": "Intro text."}],
                "subsections": [{"paragraphs": [{"text": "Nested LinkEdge note."}], "subsections": []}],
            }],
        }
        text = compose_queries.paper_text(document)
        self.assertIn("abstract about zeki.", text)
        self.assertIn("nested linkedge note.", text)


class ParseAnswerabilityTest(unittest.TestCase):
    def test_accepts_fenced_json(self):
        stdout = '```json\n{"answerable": true, "explanation": "Claim A gives the value."}\n```'
        verdict = compose_queries.parse_answerability(stdout)
        self.assertEqual(verdict, {"answerable": True, "explanation": "Claim A gives the value."})

    def test_rejects_non_boolean_answerable(self):
        with self.assertRaises(ValueError):
            compose_queries.parse_answerability('{"answerable": "yes", "explanation": "x"}')

    def test_rejects_missing_explanation(self):
        with self.assertRaises(ValueError):
            compose_queries.parse_answerability('{"answerable": false, "explanation": ""}')

    def test_rejects_malformed_json(self):
        with self.assertRaises(json.JSONDecodeError):
            compose_queries.parse_answerability("Nein, weil ...")


if __name__ == "__main__":
    unittest.main()
