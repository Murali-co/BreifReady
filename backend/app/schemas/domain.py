"""Pydantic v2 schemas mirroring all BriefReady ORM models."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Dimension = Literal[
    "goals_product",
    "users_roles",
    "pages_screens",
    "features_actions",
    "content_data_ownership",
    "integrations_payments",
    "authentication_access",
    "design_style",
    "platforms_devices",
    "non_functional",
    "timeline",
    "budget_revisions_maintenance",
    "acceptance_signoff",
]

DIMENSIONS: tuple[Dimension, ...] = (
    "goals_product",
    "users_roles",
    "pages_screens",
    "features_actions",
    "content_data_ownership",
    "integrations_payments",
    "authentication_access",
    "design_style",
    "platforms_devices",
    "non_functional",
    "timeline",
    "budget_revisions_maintenance",
    "acceptance_signoff",
)

SenderRole = Literal["client", "freelancer"]
LLMMode = Literal["live", "replay", "off"]
ClaimClassification = Literal["Confirmed", "Unclear", "Missing"]
ClaimSubtype = Literal[
    "Confirmed • Exclusion",
    "Confirmed • Client Duty",
    "Unclear • Conflict Flagged",
]


class ORMModel(BaseModel):
    """Base schema configured for SQLAlchemy ORM attribute loading."""

    model_config = ConfigDict(from_attributes=True)


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    access_token_hash: str = Field(min_length=1, max_length=128)
    expires_at: datetime | None = None


class ProjectRead(ORMModel):
    id: uuid.UUID
    title: str
    access_token_hash: str
    expires_at: datetime | None
    created_at: datetime


class MessageCreate(BaseModel):
    project_id: uuid.UUID
    turn_number: int = Field(ge=1)
    sender: SenderRole
    raw_text: str = Field(min_length=1)
    char_length: int = Field(ge=0)


class MessageRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    turn_number: int
    sender: SenderRole
    raw_text: str
    char_length: int
    created_at: datetime


class AnalysisRunCreate(BaseModel):
    project_id: uuid.UUID
    status: str = Field(min_length=1, max_length=32)
    llm_calls: int = Field(default=0, ge=0, le=4)
    latency: float = Field(default=0.0, ge=0.0)
    tokens: int = Field(default=0, ge=0)
    mode: LLMMode
    errors: list[dict[str, Any]] = Field(default_factory=list)


class AnalysisRunRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    status: str
    llm_calls: int
    latency: float
    tokens: int
    mode: LLMMode
    errors: list[dict[str, Any]]
    created_at: datetime


class ClaimCreate(BaseModel):
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None = None
    claim_text: str = Field(min_length=1)
    classification: ClaimClassification
    subtype: ClaimSubtype | None = None
    dimension: Dimension
    status: str = Field(min_length=1, max_length=32)
    nli_score: float | None = Field(default=None, ge=0.0, le=1.0)
    nli_label: str | None = Field(default=None, max_length=32)
    reason: str | None = None
    version: int = Field(default=1, ge=1)


class ClaimRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None
    claim_text: str
    classification: ClaimClassification
    subtype: ClaimSubtype | None
    dimension: Dimension
    status: str
    nli_score: float | None
    nli_label: str | None
    reason: str | None
    version: int
    created_at: datetime


class EvidenceCreate(BaseModel):
    claim_id: uuid.UUID
    message_id: uuid.UUID
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    full_clause: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_offsets(self) -> "EvidenceCreate":
        if self.end <= self.start:
            raise ValueError("Evidence end offset must be strictly greater than start offset.")
        return self


class EvidenceRead(ORMModel):
    id: uuid.UUID
    claim_id: uuid.UUID
    message_id: uuid.UUID
    start: int
    end: int
    full_clause: str
    created_at: datetime


class BlockedSuggestionCreate(BaseModel):
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None = None
    claim_text: str = Field(min_length=1)
    dimension: Dimension
    reason: str = Field(min_length=1)
    source_quote: str | None = None


class BlockedSuggestionRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None
    claim_text: str
    dimension: Dimension
    reason: str
    source_quote: str | None
    created_at: datetime


class HypothesisCreate(BaseModel):
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None = None
    decision_key: str = Field(min_length=1, max_length=128)
    scenario: dict[str, Any]


class HypothesisRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None
    decision_key: str
    scenario: dict[str, Any]
    created_at: datetime


class QuestionCreate(BaseModel):
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None = None
    rank: int = Field(ge=1)
    text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    ratings: dict[str, Any] = Field(default_factory=dict)
    score: float = Field(ge=0.0)
    pairs: list[str] = Field(default_factory=list)
    status: str = Field(min_length=1, max_length=32)


class QuestionRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None
    rank: int
    text: str
    options: list[str]
    ratings: dict[str, Any]
    score: float
    pairs: list[str]
    status: str
    created_at: datetime


class ConflictCreate(BaseModel):
    project_id: uuid.UUID
    evidence_a_id: uuid.UUID
    evidence_b_id: uuid.UUID
    status: str = Field(min_length=1, max_length=32)
    resolution_note: str | None = None

    @model_validator(mode="after")
    def validate_distinct_evidence(self) -> "ConflictCreate":
        if self.evidence_a_id == self.evidence_b_id:
            raise ValueError("Conflict evidence_a_id and evidence_b_id must differ.")
        return self


class ConflictRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    evidence_a_id: uuid.UUID
    evidence_b_id: uuid.UUID
    status: str
    resolution_note: str | None
    created_at: datetime


class VersionCreate(BaseModel):
    project_id: uuid.UUID
    number: int = Field(ge=1)
    snapshot: dict[str, Any]
    approved_at: datetime | None = None
    approved_by: str = Field(min_length=1, max_length=128)


class VersionRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    number: int
    snapshot: dict[str, Any]
    approved_at: datetime
    approved_by: str


class AuditLogCreate(BaseModel):
    project_id: uuid.UUID
    actor: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=64)
    entity_type: str = Field(min_length=1, max_length=64)
    entity_id: uuid.UUID | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogRead(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    actor: str
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    details: dict[str, Any]
    created_at: datetime
