import re

from evidence_extraction.corpus import iter_source_paragraphs
from evidence_extraction.models import (
    EvidenceCandidate,
    EvidenceValidation,
    ValidationCheck,
)


MULTIPLE_SENTENCES = re.compile(r"[.!?]\s+[A-ZÀ-ÖØ-Þ]")
DANGLING_OPENERS = re.compile(r"^(?:it|this|they|these|those|such)\b", re.IGNORECASE)


def validate_candidate(
    document: dict,
    candidate: EvidenceCandidate,
) -> EvidenceValidation:
    paragraphs = list(iter_source_paragraphs(document))
    by_id = {
        paragraph["paragraph_id"]: paragraph
        for paragraph in paragraphs
        if paragraph["paragraph_id"] is not None
    }
    checks = [
        ValidationCheck(
            name="paper_id",
            passed=candidate.paper_id == document["doc_id"],
            message=(
                "Paper ID matches the processed document."
                if candidate.paper_id == document["doc_id"]
                else "Paper ID does not match the processed document."
            ),
        )
    ]

    if candidate.paragraph_id is None:
        matches = [
            paragraph
            for paragraph in paragraphs
            if candidate.supporting_quote in paragraph["text"]
        ]
    else:
        paragraph = by_id.get(candidate.paragraph_id)
        matches = [paragraph] if (
            paragraph is not None
            and candidate.supporting_quote in paragraph["text"]
        ) else []
        checks.append(ValidationCheck(
            name="paragraph_id",
            passed=paragraph is not None,
            message=(
                "Paragraph ID exists in the document."
                if paragraph is not None
                else "Paragraph ID was not found in the document."
            ),
        ))

    checks.append(ValidationCheck(
        name="supporting_quote",
        passed=bool(matches),
        message=(
            "Supporting quote occurs verbatim in the referenced source."
            if matches
            else "Supporting quote was not found verbatim in the referenced source."
        ),
    ))
    checks.append(ValidationCheck(
        name="section",
        passed=any(match["section"] == candidate.section for match in matches),
        message=(
            "Section matches the source paragraph."
            if any(match["section"] == candidate.section for match in matches)
            else "Section does not match the source paragraph."
        ),
    ))
    checks.append(ValidationCheck(
        name="page",
        passed=candidate.page is None,
        message=(
            "No page number was invented."
            if candidate.page is None
            else "GROBID corpus has no page coordinates; page must be null."
        ),
    ))

    warnings = []
    if DANGLING_OPENERS.match(candidate.claim):
        warnings.append("Claim starts with a potentially non-standalone demonstrative pronoun.")
    if MULTIPLE_SENTENCES.search(candidate.claim):
        warnings.append("Claim contains multiple sentences and may combine separate claims.")
    if len(candidate.claim) > 600:
        warnings.append("Claim is unusually long and may not be atomic.")
    if candidate.confidence == "low":
        warnings.append("Model reported low confidence.")
    if candidate.uncertainty:
        warnings.append(f"Model uncertainty: {candidate.uncertainty}")

    return EvidenceValidation(
        passed=all(check.passed for check in checks),
        checks=checks,
        warnings=warnings,
    )


def mark_duplicate_evidence_ids(candidates, validations):
    counts = {}
    for candidate in candidates:
        counts[candidate.evidence_id] = counts.get(candidate.evidence_id, 0) + 1
    for candidate, validation in zip(candidates, validations):
        if counts[candidate.evidence_id] > 1:
            validation.checks.append(ValidationCheck(
                name="evidence_id_unique",
                passed=False,
                message=f"Evidence ID is duplicated: {candidate.evidence_id}",
            ))
            validation.passed = False
    return validations

