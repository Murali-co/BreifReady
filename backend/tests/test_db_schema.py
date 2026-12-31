"""Integration tests proving DB migrations, immutability, and constraints on Postgres."""

import os
import subprocess
import sys
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import (
    AnalysisRun,
    AuditLog,
    BlockedSuggestion,
    Claim,
    Conflict,
    Evidence,
    Hypothesis,
    Message,
    Project,
    Question,
    Version,
)
from app.db.session import create_engine, create_session_factory
from app.schemas.domain import (
    AnalysisRunRead,
    AuditLogRead,
    BlockedSuggestionRead,
    ClaimRead,
    ConflictRead,
    EvidenceRead,
    HypothesisRead,
    MessageRead,
    ProjectRead,
    QuestionRead,
    VersionRead,
)

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)


@pytest_asyncio.fixture
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Provide an async engine against the real Postgres database."""
    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Provide a session and clean up created projects after each test."""
    factory = create_session_factory(db_engine)
    async with factory() as session:
        yield session
        await session.rollback()


def test_alembic_upgrade_downgrade_roundtrip() -> None:
    """Migrations go up, down cleanly, and back up to head on real Postgres."""
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"alembic {args} failed: {result.stderr}"


async def test_messages_and_versions_are_immutable_in_db(db_session: AsyncSession) -> None:
    """DB triggers block UPDATE on messages and versions."""
    project = Project(title="Immutable Test", access_token_hash="hash_123")
    db_session.add(project)
    await db_session.flush()

    msg = Message(
        project_id=project.id,
        turn_number=1,
        sender="client",
        raw_text="Build an online store.",
        char_length=22,
    )
    ver = Version(
        project_id=project.id,
        number=1,
        snapshot={"claims": []},
        approved_at=datetime.now(UTC),
        approved_by="freelancer@example.com",
    )
    db_session.add_all([msg, ver])
    await db_session.commit()
    project_id = project.id
    msg_id = msg.id
    ver_id = ver.id

    try:
        with pytest.raises(IntegrityError, match="immutable table messages"):
            await db_session.execute(
                text("UPDATE messages SET raw_text = 'tampered' WHERE id = :id"),
                {"id": msg_id},
            )
        await db_session.rollback()

        with pytest.raises(IntegrityError, match="immutable table versions"):
            await db_session.execute(
                text("UPDATE versions SET approved_by = 'attacker' WHERE id = :id"),
                {"id": ver_id},
            )
        await db_session.rollback()
    finally:
        await db_session.execute(
            text("DELETE FROM projects WHERE id = :id"),
            {"id": project_id},
        )
        await db_session.commit()


async def test_constraints_and_many_evidences_per_claim(db_session: AsyncSession) -> None:
    """Verify unique turn numbers, valid offsets, unique versions, and distinct conflicts."""
    project = Project(title="Constraints Test", access_token_hash="hash_456")
    db_session.add(project)
    await db_session.flush()

    msg1 = Message(
        project_id=project.id,
        turn_number=1,
        sender="client",
        raw_text="Need online store and hosted checkout.",
        char_length=38,
    )
    msg2 = Message(
        project_id=project.id,
        turn_number=2,
        sender="client",
        raw_text="Use Stripe Checkout.",
        char_length=20,
    )
    db_session.add_all([msg1, msg2])
    await db_session.flush()

    claim = Claim(
        project_id=project.id,
        claim_text="Online store with Stripe Checkout",
        classification="Confirmed",
        subtype=None,
        dimension="integrations_payments",
        status="verified",
        nli_score=0.95,
        nli_label="entailment",
        version=1,
    )
    db_session.add(claim)
    await db_session.flush()

    # Many evidence rows per claim
    ev1 = Evidence(
        claim_id=claim.id,
        message_id=msg1.id,
        start=22,
        end=37,
        full_clause="Need online store and hosted checkout.",
    )
    ev2 = Evidence(
        claim_id=claim.id,
        message_id=msg2.id,
        start=4,
        end=19,
        full_clause="Use Stripe Checkout.",
    )
    db_session.add_all([ev1, ev2])
    await db_session.commit()
    project_id = project.id
    msg1_id = msg1.id
    claim_id = claim.id
    ev1_id = ev1.id

    try:
        loaded_evidences = (
            await db_session.execute(select(Evidence).where(Evidence.claim_id == claim_id))
        ).scalars().all()
        assert len(loaded_evidences) == 2

        # Duplicate (project_id, turn_number) must fail
        db_session.add(
            Message(
                project_id=project_id,
                turn_number=1,
                sender="freelancer",
                raw_text="Duplicate turn",
                char_length=14,
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

        # Invalid evidence offset (end <= start) must fail
        db_session.add(
            Evidence(
                claim_id=claim_id,
                message_id=msg1_id,
                start=10,
                end=10,
                full_clause="Invalid span",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

        # Negative evidence offset must fail
        db_session.add(
            Evidence(
                claim_id=claim_id,
                message_id=msg1_id,
                start=-1,
                end=5,
                full_clause="Negative span",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

        # Duplicate (project_id, number) on versions must fail
        db_session.add(
            Version(
                project_id=project_id,
                number=1,
                snapshot={"v": 1},
                approved_by="alice",
            )
        )
        await db_session.flush()
        db_session.add(
            Version(
                project_id=project_id,
                number=1,
                snapshot={"v": 1},
                approved_by="bob",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

        # Self-conflict (evidence_a_id == evidence_b_id) must fail
        db_session.add(
            Conflict(
                project_id=project_id,
                evidence_a_id=ev1_id,
                evidence_b_id=ev1_id,
                status="open",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()
    finally:
        await db_session.execute(
            text("DELETE FROM projects WHERE id = :id"),
            {"id": project_id},
        )
        await db_session.commit()


async def test_cascade_delete_and_pydantic_mirroring(db_session: AsyncSession) -> None:
    """Deleting a project cascades across all tables, and Pydantic schemas mirror every model."""
    project = Project(title="Cascade Test", access_token_hash="hash_789")
    db_session.add(project)
    await db_session.flush()

    msg1 = Message(
        project_id=project.id,
        turn_number=1,
        sender="client",
        raw_text="No refunds.",
        char_length=11,
    )
    msg2 = Message(
        project_id=project.id,
        turn_number=2,
        sender="client",
        raw_text="Allow refunds.",
        char_length=14,
    )
    run = AnalysisRun(
        project_id=project.id,
        status="completed",
        llm_calls=3,
        latency=1.25,
        tokens=450,
        mode="replay",
        errors=[],
    )
    db_session.add_all([msg1, msg2, run])
    await db_session.flush()

    claim = Claim(
        project_id=project.id,
        analysis_run_id=run.id,
        claim_text="Refund behavior conflict",
        classification="Unclear",
        subtype="Unclear • Conflict Flagged",
        dimension="features_actions",
        status="conflict",
        nli_score=0.88,
        nli_label="contradiction",
        reason="Conflicting refund rules",
        version=1,
    )
    db_session.add(claim)
    await db_session.flush()

    ev_a = Evidence(
        claim_id=claim.id,
        message_id=msg1.id,
        start=0,
        end=11,
        full_clause="No refunds.",
    )
    ev_b = Evidence(
        claim_id=claim.id,
        message_id=msg2.id,
        start=0,
        end=14,
        full_clause="Allow refunds.",
    )
    db_session.add_all([ev_a, ev_b])
    await db_session.flush()

    blocked = BlockedSuggestion(
        project_id=project.id,
        analysis_run_id=run.id,
        claim_text="Add customer accounts",
        dimension="authentication_access",
        reason="Negated by client",
        source_quote="No customer accounts.",
    )
    hypo = Hypothesis(
        project_id=project.id,
        analysis_run_id=run.id,
        decision_key="admin_dashboard",
        scenario={"tier": "Minimal", "core_features": ["view paid orders"]},
    )
    question = Question(
        project_id=project.id,
        analysis_run_id=run.id,
        rank=1,
        text="Which dashboard actions are needed?",
        options=["View only", "Dispatch", "Refunds", "Other", "Not sure"],
        ratings={"impact": 3, "risk": 3, "effort": 1},
        score=9.0,
        pairs=["A-B", "A-C", "B-C"],
        status="open",
    )
    conflict = Conflict(
        project_id=project.id,
        evidence_a_id=ev_a.id,
        evidence_b_id=ev_b.id,
        status="open",
    )
    version = Version(
        project_id=project.id,
        number=1,
        snapshot={"claims": ["Online store"]},
        approved_by="freelancer",
    )
    audit = AuditLog(
        project_id=project.id,
        actor="system",
        action="claim_verified",
        entity_type="claim",
        entity_id=claim.id,
        details={"rule": "conflict"},
    )
    db_session.add_all([blocked, hypo, question, conflict, version, audit])
    await db_session.commit()

    # Validate Pydantic mirrors on every ORM instance
    assert ProjectRead.model_validate(project).id == project.id
    assert MessageRead.model_validate(msg1).id == msg1.id
    assert AnalysisRunRead.model_validate(run).llm_calls == 3
    assert ClaimRead.model_validate(claim).subtype == "Unclear • Conflict Flagged"
    assert EvidenceRead.model_validate(ev_a).end == 11
    assert BlockedSuggestionRead.model_validate(blocked).id == blocked.id
    assert HypothesisRead.model_validate(hypo).decision_key == "admin_dashboard"
    assert QuestionRead.model_validate(question).rank == 1
    assert ConflictRead.model_validate(conflict).evidence_b_id == ev_b.id
    assert VersionRead.model_validate(version).number == 1
    assert AuditLogRead.model_validate(audit).action == "claim_verified"

    # Cascade delete on project
    project_id: uuid.UUID = project.id
    await db_session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
    await db_session.commit()

    table_ids = {
        "messages": msg1.id,
        "analysis_runs": run.id,
        "claims": claim.id,
        "evidence": ev_a.id,
        "blocked_suggestions": blocked.id,
        "hypotheses": hypo.id,
        "questions": question.id,
        "conflicts": conflict.id,
        "versions": version.id,
        "audit_log": audit.id,
    }
    for table, row_id in table_ids.items():
        res = await db_session.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE id = :id"),
            {"id": row_id},
        )
        assert res.scalar_one() == 0, f"Row in {table} was not cascade-deleted"


async def test_expected_indexes_exist(db_session: AsyncSession) -> None:
    """Confirm key indexes exist in PostgreSQL metadata."""
    result = await db_session.execute(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    )
    index_names = {row[0] for row in result.all()}
    expected = {
        "ix_projects_access_token_hash",
        "ix_messages_project_turn",
        "ix_analysis_runs_project_created",
        "ix_claims_project_dimension",
        "ix_claims_project_status",
        "ix_evidence_claim_id",
        "ix_evidence_message_id",
        "ix_blocked_suggestions_project_id",
        "ix_hypotheses_project_decision",
        "ix_questions_project_rank",
        "ix_conflicts_project_status",
        "ix_versions_project_number",
        "ix_audit_log_project_created",
    }
    assert expected.issubset(index_names)
