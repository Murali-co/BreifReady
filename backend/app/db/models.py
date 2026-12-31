"""SQLAlchemy 2.0 ORM models for all BriefReady database tables."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    """Client scoping project container."""

    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    access_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    claims: Mapped[list["Claim"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    blocked_suggestions: Mapped[list["BlockedSuggestion"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    hypotheses: Mapped[list["Hypothesis"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    questions: Mapped[list["Question"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    conflicts: Mapped[list["Conflict"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    versions: Mapped[list["Version"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (Index("ix_projects_access_token_hash", "access_token_hash"),)


class Message(Base):
    """Immutable normalized client or freelancer message turn."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sender: Mapped[str] = mapped_column(String(20), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    char_length: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="messages")
    evidences: Mapped[list["Evidence"]] = relationship(
        back_populates="message", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint("project_id", "turn_number", name="uq_messages_project_turn"),
        CheckConstraint("turn_number >= 1", name="turn_number_positive"),
        CheckConstraint("sender IN ('client', 'freelancer')", name="valid_sender"),
        CheckConstraint("char_length >= 0", name="char_length_non_negative"),
        Index("ix_messages_project_turn", "project_id", "turn_number"),
    )


class AnalysisRun(Base):
    """Telemetry and status record for one pipeline run."""

    __tablename__ = "analysis_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="analysis_runs")

    __table_args__ = (
        CheckConstraint("llm_calls >= 0 AND llm_calls <= 4", name="llm_calls_budget"),
        CheckConstraint("latency >= 0", name="latency_non_negative"),
        CheckConstraint("tokens >= 0", name="tokens_non_negative"),
        CheckConstraint("mode IN ('live', 'replay', 'off')", name="valid_mode"),
        Index("ix_analysis_runs_project_created", "project_id", "created_at"),
    )


class Claim(Base):
    """Audited scope claim produced by extraction and verification."""

    __tablename__ = "claims"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True
    )
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    subtype: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    nli_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    nli_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="claims")
    evidences: Mapped[list["Evidence"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(
            "classification IN ('Confirmed', 'Unclear', 'Missing')",
            name="valid_classification",
        ),
        CheckConstraint(
            "subtype IS NULL OR subtype IN ("
            "'Confirmed • Exclusion', 'Confirmed • Client Duty', 'Unclear • Conflict Flagged'"
            ")",
            name="valid_subtype",
        ),
        CheckConstraint(
            "nli_score IS NULL OR (nli_score >= 0.0 AND nli_score <= 1.0)",
            name="valid_nli_score",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_claims_project_dimension", "project_id", "dimension"),
        Index("ix_claims_project_status", "project_id", "status"),
    )


class Evidence(Base):
    """Exact code-point span linking a claim back to a source message."""

    __tablename__ = "evidence"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    start: Mapped[int] = mapped_column(Integer, nullable=False)
    end: Mapped[int] = mapped_column(Integer, nullable=False)
    full_clause: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    claim: Mapped["Claim"] = relationship(back_populates="evidences")
    message: Mapped["Message"] = relationship(back_populates="evidences")

    __table_args__ = (
        CheckConstraint('"start" >= 0 AND "end" > "start"', name="valid_offsets"),
        Index("ix_evidence_claim_id", "claim_id"),
        Index("ix_evidence_message_id", "message_id"),
    )


class BlockedSuggestion(Base):
    """Rejected / blocked candidate claim logged with verification failure reason."""

    __tablename__ = "blocked_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True
    )
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="blocked_suggestions")

    __table_args__ = (Index("ix_blocked_suggestions_project_id", "project_id"),)


class Hypothesis(Base):
    """Isolated divergence scenarios (never copied into claims/checklist/brief/baseline)."""

    __tablename__ = "hypotheses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True
    )
    decision_key: Mapped[str] = mapped_column(String(128), nullable=False)
    scenario: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="hypotheses")

    __table_args__ = (Index("ix_hypotheses_project_decision", "project_id", "decision_key"),)


class Question(Base):
    """Ranked clarification question for the client (max 5 active)."""

    __tablename__ = "questions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    ratings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    pairs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="questions")

    __table_args__ = (
        CheckConstraint("rank >= 1", name="rank_positive"),
        CheckConstraint("score >= 0.0", name="score_non_negative"),
        Index("ix_questions_project_rank", "project_id", "rank"),
    )


class Conflict(Base):
    """Detected contradiction between two evidence spans."""

    __tablename__ = "conflicts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    evidence_a_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="CASCADE"), nullable=False
    )
    evidence_b_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="conflicts")

    __table_args__ = (
        CheckConstraint("evidence_a_id <> evidence_b_id", name="distinct_evidence"),
        Index("ix_conflicts_project_status", "project_id", "status"),
    )


class Version(Base):
    """Immutable human-approved baseline snapshot."""

    __tablename__ = "versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    approved_by: Mapped[str] = mapped_column(String(128), nullable=False)

    project: Mapped["Project"] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_versions_project_number"),
        CheckConstraint("number >= 1", name="number_positive"),
        Index("ix_versions_project_number", "project_id", "number"),
    )


class AuditLog(Base):
    """Append-only audit trail for verification, approvals, and state changes."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="audit_logs")

    __table_args__ = (Index("ix_audit_log_project_created", "project_id", "created_at"),)
