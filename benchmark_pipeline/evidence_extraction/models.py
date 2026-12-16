from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


EvidenceType = Literal[
    "finding",
    "method",
    "procedure",
    "experimental_result",
    "comparison",
    "relationship",
    "limitation",
    "advantage",
    "disadvantage",
]
Confidence = Literal["high", "medium", "low"]


class EvidenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    evidence_id: str = Field(min_length=1)
    paper_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    evidence_type: EvidenceType
    supporting_quote: str = Field(min_length=1)
    section: str = Field(min_length=1)
    page: int | None = None
    paragraph_id: str | None = None
    entities: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    confidence: Confidence
    uncertainty: str | None = None

    @field_validator("entities", "topics", "limitations")
    @classmethod
    def remove_empty_values(cls, values):
        return [value.strip() for value in values if value and value.strip()]


class ExtractionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paper_focus: str | None = None
    evidence_candidates: list[EvidenceCandidate]


class ValidationCheck(BaseModel):
    name: str
    passed: bool
    message: str


class EvidenceValidation(BaseModel):
    passed: bool
    checks: list[ValidationCheck]
    warnings: list[str] = Field(default_factory=list)


class ValidatedEvidenceCandidate(BaseModel):
    evidence: EvidenceCandidate
    validation: EvidenceValidation


class UsageInfo(BaseModel):
    request_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    premium_request_cost: float = 0
    total_nano_aiu: int = 0
    ai_credits: float = 0
    api_duration_ms: int = 0
    ai_credits_status: str | None = None


class ProcessingInfo(BaseModel):
    copilot_cli_version: str | None
    model: str
    prompt_version: str
    started_at: str
    finished_at: str
    duration_seconds: float
    document_sha256: str
    request_count: int
    retry_count: int
    usage: UsageInfo | None = None
    status: str
    chunking_strategy: str
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DocumentResult(BaseModel):
    document: dict
    processing: ProcessingInfo
    paper_focus: str | None = None
    evidence_candidates: list[ValidatedEvidenceCandidate]

