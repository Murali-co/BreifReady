"""OpenAPI request/response Pydantic schemas for Phase 6+ project endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.pipeline.extractor import OwnerRole
from app.schemas.domain import (
    AnalysisRunRead,
    AuditLogRead,
    BlockedSuggestionRead,
    ClaimClassification,
    ClaimSubtype,
    ConflictRead,
    Dimension,
    EvidenceRead,
    HypothesisRead,
    MessageRead,
    QuestionRead,
    SenderRole,
    VersionRead,
)


class ProjectCreateRequest(BaseModel):
    """Payload to create a scoping project and issue its secret access token."""

    title: str = Field(min_length=1, max_length=255)


class ProjectCreateResponse(BaseModel):
    """Created project details; access_token is returned once on creation."""

    id: uuid.UUID
    title: str
    access_token: str
    expires_at: datetime | None
    created_at: datetime


class AnalyzeRequest(BaseModel):
    """Request to ingest initial/new message text and run the 4-call analysis pipeline."""

    raw_text: str | None = Field(default=None, max_length=20000)
    sender: SenderRole = "client"
    idempotency_key: str | None = Field(default=None, max_length=128)


class ClaimPatchRequest(BaseModel):
    """Inline edit payload for a claim, which re-runs the Verification Gate."""

    claim_text: str = Field(min_length=1, max_length=1000)
    quote: str | None = Field(default=None, max_length=2000)
    sentence_id: str | None = Field(default=None, max_length=32)
    occurrence: int = Field(default=1, ge=1)
    dimension: Dimension | None = None
    owner: OwnerRole = "unspecified"
    proposed_classification: ClaimClassification = "Confirmed"


class ApproveRequest(BaseModel):
    """Explicit human click approval payload to create an immutable baseline version."""

    approved_by: str = Field(min_length=1, max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128)
    resolve_proposed_changes: bool = True
    reviewed_flagged_items: bool = True
    confirmed_latest_reply: bool = True
    reviewed_uncertain_reply: bool = False


class QuestionAnswerInput(BaseModel):
    """Explicit client answer mapped to an open question."""

    question_id: uuid.UUID
    answer: str = Field(min_length=1, max_length=1000)


class ReplyRequest(BaseModel):
    """Follow-up client or freelancer reply (M2, M3, M4...) for multi-turn reconciliation."""

    raw_text: str = Field(min_length=1, max_length=20000)
    sender: SenderRole = "client"
    question_answers: list[QuestionAnswerInput] = Field(default_factory=list)
    idempotency_key: str | None = Field(default=None, max_length=128)


class ImpactAreaRead(BaseModel):
    """Single area in the 8-area proposed change impact preview."""

    area: str
    impact: str


class ProposedChangeRead(BaseModel):
    """Pending proposed resolution awaiting human approval before retiring the old rule."""

    old_claim_id: str
    old_rule_text: str
    new_rule_text: str
    status: str
    source: str = "template"
    impact_preview: list[ImpactAreaRead] = Field(default_factory=list)
    date_flags: list[dict[str, str]] = Field(default_factory=list)


class ClaimWithEvidenceRead(BaseModel):
    """Claim record along with all linked evidence spans."""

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
    evidences: list[EvidenceRead] = Field(default_factory=list)


class BriefSummary(BaseModel):
    """Structured brief groups derived from verified claims only."""

    confirmed: list[ClaimWithEvidenceRead] = Field(default_factory=list)
    exclusions: list[ClaimWithEvidenceRead] = Field(default_factory=list)
    client_duties: list[ClaimWithEvidenceRead] = Field(default_factory=list)
    to_be_confirmed: list[ClaimWithEvidenceRead] = Field(default_factory=list)


class ProjectMetaRead(BaseModel):
    """Public project metadata (never exposes access_token_hash)."""

    id: uuid.UUID
    title: str
    expires_at: datetime | None
    created_at: datetime


class ProjectWorkspaceResponse(BaseModel):
    """Full project workspace state returned by GET /projects/{id} and POST analyze."""

    project: ProjectMetaRead
    messages: list[MessageRead] = Field(default_factory=list)
    latest_run: AnalysisRunRead | None = None
    is_verified_live: bool = False
    template_fallbacks: list[str] = Field(default_factory=list)
    claims: list[ClaimWithEvidenceRead] = Field(default_factory=list)
    blocked_suggestions: list[BlockedSuggestionRead] = Field(default_factory=list)
    hypotheses: list[HypothesisRead] = Field(default_factory=list)
    questions: list[QuestionRead] = Field(default_factory=list)
    conflicts: list[ConflictRead] = Field(default_factory=list)
    versions: list[VersionRead] = Field(default_factory=list)
    audit_log: list[AuditLogRead] = Field(default_factory=list)
    blockers_count: int = 0
    hold_estimate: bool = False
    brief_summary: BriefSummary = Field(default_factory=BriefSummary)
    proposed_changes: list[ProposedChangeRead] = Field(default_factory=list)
    date_review_flags: list[dict[str, str]] = Field(default_factory=list)


class ClaimPatchResponse(BaseModel):
    """Outcome of editing a claim and re-running the verification gate."""

    claim: ClaimWithEvidenceRead
    gate_status: str
    reason: str
    blocked_suggestion: BlockedSuggestionRead | None = None


class QuestionsTextResponse(BaseModel):
    """Plain-text formatted ranked client questions for copy-paste."""

    project_id: uuid.UUID
    count: int
    text: str


class DeleteProjectResponse(BaseModel):
    """Confirmation payload when a project is deleted."""

    deleted: bool
    id: uuid.UUID


class VersionDiffResponse(BaseModel):
    """Comparison between two baseline versions (used in Phase 8)."""

    project_id: uuid.UUID
    from_version: int
    to_version: int
    added_claims: list[dict[str, Any]] = Field(default_factory=list)
    removed_claims: list[dict[str, Any]] = Field(default_factory=list)
    changed_claims: list[dict[str, Any]] = Field(default_factory=list)


class SimulateRequest(BaseModel):
    """Deterministic read-only simulation input using stored scenarios & open questions."""

    answers: list[QuestionAnswerInput] = Field(default_factory=list)
    decision_tiers: dict[str, str] = Field(default_factory=dict)


class SimulatedScenarioRead(BaseModel):
    """Matched stored hypothesis scenario selected during simulation."""

    decision_key: str
    tier: str
    summary: str
    core_features: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    external_dependencies: list[str] = Field(default_factory=list)
    architecture_and_db: list[str] = Field(default_factory=list)
    testing: list[str] = Field(default_factory=list)
    complexity: str
    risk: str


class SimulateResponse(BaseModel):
    """Read-only deterministic simulation output (zero LLM calls, zero DB writes)."""

    project_id: uuid.UUID
    is_simulation: bool = True
    label: str = "Simulated Preview (Read-Only — No Database Changes, No LLM Calls)"
    selected_scenarios: list[SimulatedScenarioRead] = Field(default_factory=list)
    added_features: list[str] = Field(default_factory=list)
    added_permissions: list[str] = Field(default_factory=list)
    added_dependencies: list[str] = Field(default_factory=list)
    highest_complexity: str = "low"
    remaining_open_questions: int = 0
    unresolved_question_ids: list[uuid.UUID] = Field(default_factory=list)
