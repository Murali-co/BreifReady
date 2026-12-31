"""Initial BriefReady database schema with immutability triggers.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-31 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("access_token_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
    )
    op.create_index("ix_projects_access_token_hash", "projects", ["access_token_hash"])

    op.create_table(
        "messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("sender", sa.String(length=20), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("char_length", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("turn_number >= 1", name="ck_messages_turn_number_positive"),
        sa.CheckConstraint("sender IN ('client', 'freelancer')", name="ck_messages_valid_sender"),
        sa.CheckConstraint("char_length >= 0", name="ck_messages_char_length_non_negative"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_messages_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_messages"),
        sa.UniqueConstraint("project_id", "turn_number", name="uq_messages_project_turn"),
    )
    op.create_index("ix_messages_project_turn", "messages", ["project_id", "turn_number"])

    op.create_table(
        "analysis_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("llm_calls", sa.Integer(), nullable=False),
        sa.Column("latency", sa.Float(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("errors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "llm_calls >= 0 AND llm_calls <= 4",
            name="ck_analysis_runs_llm_calls_budget",
        ),
        sa.CheckConstraint("latency >= 0", name="ck_analysis_runs_latency_non_negative"),
        sa.CheckConstraint("tokens >= 0", name="ck_analysis_runs_tokens_non_negative"),
        sa.CheckConstraint("mode IN ('live', 'replay', 'off')", name="ck_analysis_runs_valid_mode"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_analysis_runs_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_analysis_runs"),
    )
    op.create_index(
        "ix_analysis_runs_project_created", "analysis_runs", ["project_id", "created_at"]
    )

    op.create_table(
        "claims",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("subtype", sa.String(length=64), nullable=True),
        sa.Column("dimension", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("nli_score", sa.Float(), nullable=True),
        sa.Column("nli_label", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "classification IN ('Confirmed', 'Unclear', 'Missing')",
            name="ck_claims_valid_classification",
        ),
        sa.CheckConstraint(
            "subtype IS NULL OR subtype IN ("
            "'Confirmed • Exclusion', 'Confirmed • Client Duty', 'Unclear • Conflict Flagged'"
            ")",
            name="ck_claims_valid_subtype",
        ),
        sa.CheckConstraint(
            "nli_score IS NULL OR (nli_score >= 0.0 AND nli_score <= 1.0)",
            name="ck_claims_valid_nli_score",
        ),
        sa.CheckConstraint("version >= 1", name="ck_claims_version_positive"),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_runs.id"],
            name="fk_claims_analysis_run_id_analysis_runs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_claims_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_claims"),
    )
    op.create_index("ix_claims_project_dimension", "claims", ["project_id", "dimension"])
    op.create_index("ix_claims_project_status", "claims", ["project_id", "status"])

    op.create_table(
        "evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("claim_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("full_clause", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('"start" >= 0 AND "end" > "start"', name="ck_evidence_valid_offsets"),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name="fk_evidence_claim_id_claims", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name="fk_evidence_message_id_messages",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_evidence"),
    )
    op.create_index("ix_evidence_claim_id", "evidence", ["claim_id"])
    op.create_index("ix_evidence_message_id", "evidence", ["message_id"])

    op.create_table(
        "blocked_suggestions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("dimension", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_runs.id"],
            name="fk_blocked_suggestions_analysis_run_id_analysis_runs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_blocked_suggestions_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_blocked_suggestions"),
    )
    op.create_index("ix_blocked_suggestions_project_id", "blocked_suggestions", ["project_id"])

    op.create_table(
        "hypotheses",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision_key", sa.String(length=128), nullable=False),
        sa.Column("scenario", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_runs.id"],
            name="fk_hypotheses_analysis_run_id_analysis_runs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_hypotheses_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_hypotheses"),
    )
    op.create_index("ix_hypotheses_project_decision", "hypotheses", ["project_id", "decision_key"])

    op.create_table(
        "questions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ratings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("pairs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rank >= 1", name="ck_questions_rank_positive"),
        sa.CheckConstraint("score >= 0.0", name="ck_questions_score_non_negative"),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_runs.id"],
            name="fk_questions_analysis_run_id_analysis_runs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_questions_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_questions"),
    )
    op.create_index("ix_questions_project_rank", "questions", ["project_id", "rank"])

    op.create_table(
        "conflicts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("evidence_a_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("evidence_b_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("evidence_a_id <> evidence_b_id", name="ck_conflicts_distinct_evidence"),
        sa.ForeignKeyConstraint(
            ["evidence_a_id"],
            ["evidence.id"],
            name="fk_conflicts_evidence_a_id_evidence",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_b_id"],
            ["evidence.id"],
            name="fk_conflicts_evidence_b_id_evidence",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_conflicts_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_conflicts"),
    )
    op.create_index("ix_conflicts_project_status", "conflicts", ["project_id", "status"])

    op.create_table(
        "versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by", sa.String(length=128), nullable=False),
        sa.CheckConstraint("number >= 1", name="ck_versions_number_positive"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_versions_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_versions"),
        sa.UniqueConstraint("project_id", "number", name="uq_versions_project_number"),
    )
    op.create_index("ix_versions_project_number", "versions", ["project_id", "number"])

    op.create_table(
        "audit_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_audit_log_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
    )
    op.create_index("ix_audit_log_project_created", "audit_log", ["project_id", "created_at"])

    # Database-level immutability triggers for messages and versions.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_immutable_row_update()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Updates to immutable table % are forbidden', TG_TABLE_NAME
                USING ERRCODE = 'check_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_messages_no_update
        BEFORE UPDATE ON messages
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_row_update();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_versions_no_update
        BEFORE UPDATE ON versions
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_row_update();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_versions_no_update ON versions;")
    op.execute("DROP TRIGGER IF EXISTS trg_messages_no_update ON messages;")
    op.execute("DROP FUNCTION IF EXISTS prevent_immutable_row_update();")

    op.drop_index("ix_audit_log_project_created", table_name="audit_log")
    op.drop_table("audit_log")

    op.drop_index("ix_versions_project_number", table_name="versions")
    op.drop_table("versions")

    op.drop_index("ix_conflicts_project_status", table_name="conflicts")
    op.drop_table("conflicts")

    op.drop_index("ix_questions_project_rank", table_name="questions")
    op.drop_table("questions")

    op.drop_index("ix_hypotheses_project_decision", table_name="hypotheses")
    op.drop_table("hypotheses")

    op.drop_index("ix_blocked_suggestions_project_id", table_name="blocked_suggestions")
    op.drop_table("blocked_suggestions")

    op.drop_index("ix_evidence_message_id", table_name="evidence")
    op.drop_index("ix_evidence_claim_id", table_name="evidence")
    op.drop_table("evidence")

    op.drop_index("ix_claims_project_status", table_name="claims")
    op.drop_index("ix_claims_project_dimension", table_name="claims")
    op.drop_table("claims")

    op.drop_index("ix_analysis_runs_project_created", table_name="analysis_runs")
    op.drop_table("analysis_runs")

    op.drop_index("ix_messages_project_turn", table_name="messages")
    op.drop_table("messages")

    op.drop_index("ix_projects_access_token_hash", table_name="projects")
    op.drop_table("projects")
