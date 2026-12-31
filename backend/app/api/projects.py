"""FastAPI routes for BriefReady projects, analysis, inline edits, approval, and export."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, status
from fastapi import Path as ApiPath
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.auth import (
    default_expiry,
    extract_bearer_or_header_token,
    generate_project_token,
    load_authorized_project,
)
from app.api.errors import APIError
from app.api.schemas import (
    AnalyzeRequest,
    ApproveRequest,
    BriefSummary,
    ClaimPatchRequest,
    ClaimPatchResponse,
    ClaimWithEvidenceRead,
    DeleteProjectResponse,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectMetaRead,
    ProjectWorkspaceResponse,
    QuestionsTextResponse,
)
from app.config import Settings, get_settings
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
from app.db.session import get_db_session
from app.llm.client import LLMClient, ReplayStore
from app.pipeline.divergence import assert_no_hypotheses_in_brief_or_snapshot
from app.pipeline.normalizer import (
    NormalizedMessage,
    normalize_message,
    segment_sentences,
)
from app.pipeline.orchestrator import run_analysis_pipeline
from app.pipeline.verifier import ClaimInput, VerificationResult, verify_claim
from app.schemas.domain import (
    AnalysisRunRead,
    AuditLogRead,
    BlockedSuggestionRead,
    ConflictRead,
    EvidenceRead,
    HypothesisRead,
    MessageRead,
    QuestionRead,
    SenderRole,
    VersionRead,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def get_llm_client(settings: Annotated[Settings, Depends(get_settings)]) -> LLMClient:
    """Dependency providing the unified LLMClient (overridable in tests)."""
    replay_dir = Path(__file__).resolve().parents[3] / "eval" / "replay"
    return LLMClient(settings=settings, replay_store=ReplayStore(replay_dir=replay_dir))


def _message_orm_to_normalized(msg: Message) -> NormalizedMessage:
    msg_id = f"M{msg.turn_number}"
    sender: SenderRole = "client" if msg.sender == "client" else "freelancer"
    return NormalizedMessage(
        message_id=msg_id,
        turn_number=msg.turn_number,
        sender=sender,
        text=msg.raw_text,
        char_length=msg.char_length,
        sentences=segment_sentences(msg.raw_text, msg_id),
    )


def _claim_orm_to_schema(claim: Claim) -> ClaimWithEvidenceRead:
    return ClaimWithEvidenceRead(
        id=claim.id,
        project_id=claim.project_id,
        analysis_run_id=claim.analysis_run_id,
        claim_text=claim.claim_text,
        classification=claim.classification,
        subtype=claim.subtype,
        dimension=claim.dimension,
        status=claim.status,
        nli_score=claim.nli_score,
        nli_label=claim.nli_label,
        reason=claim.reason,
        version=claim.version,
        created_at=claim.created_at,
        evidences=[EvidenceRead.model_validate(ev) for ev in claim.evidences],
    )


async def build_workspace_response(
    session: AsyncSession, project: Project
) -> ProjectWorkspaceResponse:
    """Load full project workspace state and compute blockers and brief groups."""
    messages = list(
        (
            await session.execute(
                select(Message)
                .where(Message.project_id == project.id)
                .order_by(Message.turn_number.asc())
            )
        )
        .scalars()
        .all()
    )
    latest_run = (
        await session.execute(
            select(AnalysisRun)
            .where(AnalysisRun.project_id == project.id)
            .order_by(AnalysisRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    claims = list(
        (
            await session.execute(
                select(Claim)
                .options(selectinload(Claim.evidences))
                .where(Claim.project_id == project.id)
                .order_by(Claim.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    blocked = list(
        (
            await session.execute(
                select(BlockedSuggestion)
                .where(BlockedSuggestion.project_id == project.id)
                .order_by(BlockedSuggestion.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    hypotheses = list(
        (
            await session.execute(
                select(Hypothesis)
                .where(Hypothesis.project_id == project.id)
                .order_by(Hypothesis.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    questions = list(
        (
            await session.execute(
                select(Question)
                .where(Question.project_id == project.id)
                .order_by(Question.rank.asc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    conflicts = list(
        (
            await session.execute(
                select(Conflict)
                .where(Conflict.project_id == project.id)
                .order_by(Conflict.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    versions = list(
        (
            await session.execute(
                select(Version)
                .where(Version.project_id == project.id)
                .order_by(Version.number.desc())
            )
        )
        .scalars()
        .all()
    )
    audit_logs = list(
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.project_id == project.id)
                .order_by(AuditLog.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    claim_schemas = [_claim_orm_to_schema(c) for c in claims if c.status != "retired"]
    active_claims = [c for c in claim_schemas if c.status == "verified"]

    confirmed = [
        c for c in active_claims if c.classification == "Confirmed" and c.subtype is None
    ]
    exclusions = [c for c in active_claims if c.subtype == "Confirmed • Exclusion"]
    client_duties = [c for c in active_claims if c.subtype == "Confirmed • Client Duty"]
    to_be_confirmed = [c for c in active_claims if c.classification in ("Unclear", "Missing")]

    open_conflicts = sum(1 for cf in conflicts if cf.status == "open")
    open_unclear_missing = len(to_be_confirmed)
    blockers_count = open_conflicts + open_unclear_missing

    return ProjectWorkspaceResponse(
        project=ProjectMetaRead(
            id=project.id,
            title=project.title,
            expires_at=project.expires_at,
            created_at=project.created_at,
        ),
        messages=[MessageRead.model_validate(m) for m in messages],
        latest_run=AnalysisRunRead.model_validate(latest_run) if latest_run else None,
        is_verified_live=bool(latest_run and latest_run.mode == "live"),
        claims=claim_schemas,
        blocked_suggestions=[BlockedSuggestionRead.model_validate(b) for b in blocked],
        hypotheses=[HypothesisRead.model_validate(h) for h in hypotheses],
        questions=[QuestionRead.model_validate(q) for q in questions],
        conflicts=[ConflictRead.model_validate(cf) for cf in conflicts],
        versions=[VersionRead.model_validate(v) for v in versions],
        audit_log=[AuditLogRead.model_validate(a) for a in audit_logs],
        blockers_count=blockers_count,
        hold_estimate=blockers_count > 0,
        brief_summary=BriefSummary(
            confirmed=confirmed,
            exclusions=exclusions,
            client_duties=client_duties,
            to_be_confirmed=to_be_confirmed,
        ),
    )


async def _find_idempotent_audit(
    session: AsyncSession, project_id: uuid.UUID, action: str, key: str
) -> AuditLog | None:
    logs = (
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.project_id == project_id, AuditLog.action == action)
                .order_by(AuditLog.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    for entry in logs:
        if entry.details.get("idempotency_key") == key:
            return entry
    return None


@router.post("", response_model=ProjectCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreateRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProjectCreateResponse:
    """Create a project and return its one-time secret access token."""
    raw_token, token_hash = generate_project_token()
    project = Project(
        title=body.title.strip(),
        access_token_hash=token_hash,
        expires_at=default_expiry(settings.project_token_ttl_days),
    )
    session.add(project)
    await session.flush()

    session.add(
        AuditLog(
            project_id=project.id,
            actor="user",
            action="project_created",
            entity_type="project",
            entity_id=project.id,
            details={"title": project.title},
        )
    )
    await session.commit()
    await session.refresh(project)

    return ProjectCreateResponse(
        id=project.id,
        title=project.title,
        access_token=raw_token,
        expires_at=project.expires_at,
        created_at=project.created_at,
    )


@router.post("/{project_id}/analyze", response_model=ProjectWorkspaceResponse)
async def analyze_project(
    body: AnalyzeRequest,
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
    idempotency_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProjectWorkspaceResponse:
    """Ingest optional message text and run Extraction -> Verification -> Divergence -> Ranker."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    idem_key = (idempotency_header or body.idempotency_key or "").strip() or None
    if idem_key:
        existing = await _find_idempotent_audit(
            session, project.id, "analyze_idempotency", idem_key
        )
        if existing is not None:
            return await build_workspace_response(session, project)

    # Load existing immutable messages
    existing_messages = list(
        (
            await session.execute(
                select(Message)
                .where(Message.project_id == project.id)
                .order_by(Message.turn_number.asc())
            )
        )
        .scalars()
        .all()
    )

    if body.raw_text is not None:
        next_turn = (existing_messages[-1].turn_number + 1) if existing_messages else 1
        norm = normalize_message(body.raw_text, turn_number=next_turn, sender=body.sender)
        msg_row = Message(
            project_id=project.id,
            turn_number=norm.turn_number,
            sender=norm.sender,
            raw_text=norm.text,
            char_length=norm.char_length,
        )
        session.add(msg_row)
        await session.flush()
        existing_messages.append(msg_row)

    if not existing_messages:
        raise APIError(
            status_code=422,
            code="no_messages",
            message="Provide raw_text or add at least one message before analyzing.",
        )

    normalized_thread = [_message_orm_to_normalized(m) for m in existing_messages]
    msg_id_by_label = {f"M{m.turn_number}": m.id for m in existing_messages}

    pipeline_out = await run_analysis_pipeline(
        messages=normalized_thread,
        llm_client=llm_client,
    )

    run_row = AnalysisRun(
        project_id=project.id,
        status="completed",
        llm_calls=pipeline_out.llm_calls,
        latency=pipeline_out.latency_seconds,
        tokens=pipeline_out.tokens,
        mode=pipeline_out.mode,
        errors=[],
    )
    session.add(run_row)
    await session.flush()

    # Clear previous unapproved working claims/hypotheses/questions for clean re-analysis
    await session.execute(delete(Claim).where(Claim.project_id == project.id))
    await session.execute(delete(Hypothesis).where(Hypothesis.project_id == project.id))
    await session.execute(delete(Question).where(Question.project_id == project.id))

    for res in pipeline_out.verified_claims:
        claim_row = Claim(
            project_id=project.id,
            analysis_run_id=run_row.id,
            claim_text=res.claim_text,
            classification=res.classification or "Unclear",
            subtype=res.subtype,
            dimension=res.dimension,
            status=res.status,
            nli_score=res.nli_score,
            nli_label=res.nli_label,
            reason=res.reason,
            version=1,
        )
        session.add(claim_row)
        await session.flush()
        if res.evidence is not None and res.evidence.message_id in msg_id_by_label:
            session.add(
                Evidence(
                    claim_id=claim_row.id,
                    message_id=msg_id_by_label[res.evidence.message_id],
                    start=res.evidence.start,
                    end=res.evidence.end,
                    full_clause=res.evidence.full_clause,
                )
            )

    for blocked in pipeline_out.blocked_suggestions:
        session.add(
            BlockedSuggestion(
                project_id=project.id,
                analysis_run_id=run_row.id,
                claim_text=blocked.claim_text,
                dimension=blocked.dimension,
                reason=blocked.reason,
                source_quote=blocked.evidence.full_clause if blocked.evidence else None,
            )
        )

    for dec in pipeline_out.divergence.decisions:
        for scenario in dec.scenarios:
            session.add(
                Hypothesis(
                    project_id=project.id,
                    analysis_run_id=run_row.id,
                    decision_key=dec.decision_key,
                    scenario=scenario.model_dump(),
                )
            )

    for q in pipeline_out.ranking.questions[:5]:
        session.add(
            Question(
                project_id=project.id,
                analysis_run_id=run_row.id,
                rank=q.rank,
                text=q.text,
                options=list(q.options),
                ratings=q.ratings,
                score=q.score,
                pairs=list(q.pairs),
                status=q.status,
            )
        )

    session.add(
        AuditLog(
            project_id=project.id,
            actor="system",
            action="analyze_idempotency" if idem_key else "analysis_completed",
            entity_type="analysis_run",
            entity_id=run_row.id,
            details={
                "idempotency_key": idem_key,
                "mode": pipeline_out.mode,
                "llm_calls": pipeline_out.llm_calls,
                "verified_count": len(pipeline_out.verified_claims),
                "blocked_count": len(pipeline_out.blocked_suggestions),
            },
        )
    )
    await session.commit()
    return await build_workspace_response(session, project)


@router.get("/{project_id}", response_model=ProjectWorkspaceResponse)
async def get_project(
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProjectWorkspaceResponse:
    """Return full project workspace state."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    return await build_workspace_response(session, project)


@router.patch("/{project_id}/claims/{claim_id}", response_model=ClaimPatchResponse)
async def patch_claim(
    body: ClaimPatchRequest,
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    claim_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ClaimPatchResponse:
    """Edit a claim inline and re-run the Verification Gate (SPEC Section 5D)."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )

    claim = (
        await session.execute(
            select(Claim)
            .options(selectinload(Claim.evidences))
            .where(Claim.id == claim_id, Claim.project_id == project.id)
        )
    ).scalar_one_or_none()
    if claim is None:
        raise APIError(status_code=404, code="claim_not_found", message="Claim not found.")

    messages = list(
        (
            await session.execute(
                select(Message)
                .where(Message.project_id == project.id)
                .order_by(Message.turn_number.asc())
            )
        )
        .scalars()
        .all()
    )
    normalized_thread = [_message_orm_to_normalized(m) for m in messages]
    msg_id_by_label = {f"M{m.turn_number}": m.id for m in messages}
    label_by_msg_id = {m.id: f"M{m.turn_number}" for m in messages}

    fallback_quote = body.quote
    fallback_sentence_id = body.sentence_id
    if fallback_quote is None and claim.evidences:
        first_ev = claim.evidences[0]
        source_msg = next((m for m in messages if m.id == first_ev.message_id), None)
        if source_msg is not None:
            fallback_quote = source_msg.raw_text[first_ev.start : first_ev.end]
            if fallback_sentence_id is None:
                fallback_sentence_id = label_by_msg_id.get(source_msg.id)

    gate_input = ClaimInput(
        claim_text=body.claim_text,
        quote=fallback_quote,
        sentence_id=fallback_sentence_id,
        occurrence=body.occurrence,
        proposed_classification=body.proposed_classification,
        dimension=body.dimension or claim.dimension,
        owner=body.owner,
    )
    res = verify_claim(gate_input, normalized_thread)

    blocked_schema: BlockedSuggestionRead | None = None
    if res.status == "rejected":
        blocked_row = BlockedSuggestion(
            project_id=project.id,
            analysis_run_id=claim.analysis_run_id,
            claim_text=body.claim_text,
            dimension=gate_input.dimension,
            reason=res.reason,
            source_quote=res.evidence.full_clause if res.evidence else fallback_quote,
        )
        session.add(blocked_row)
        claim.reason = res.reason
        claim.nli_score = res.nli_score
        claim.nli_label = res.nli_label
        session.add(
            AuditLog(
                project_id=project.id,
                actor="user",
                action="claim_patch_rejected",
                entity_type="claim",
                entity_id=claim.id,
                details={"reason": res.reason, "edited_text": body.claim_text},
            )
        )
        await session.commit()
        await session.refresh(blocked_row)
        await session.refresh(claim)
        blocked_schema = BlockedSuggestionRead.model_validate(blocked_row)
        return ClaimPatchResponse(
            claim=_claim_orm_to_schema(claim),
            gate_status="rejected",
            reason=res.reason,
            blocked_suggestion=blocked_schema,
        )

    claim.claim_text = res.claim_text
    claim.classification = res.classification or "Unclear"
    claim.subtype = res.subtype
    claim.dimension = res.dimension
    claim.status = "verified"
    claim.nli_score = res.nli_score
    claim.nli_label = res.nli_label
    claim.reason = res.reason

    await session.execute(delete(Evidence).where(Evidence.claim_id == claim.id))
    await session.flush()
    if res.evidence is not None and res.evidence.message_id in msg_id_by_label:
        session.add(
            Evidence(
                claim_id=claim.id,
                message_id=msg_id_by_label[res.evidence.message_id],
                start=res.evidence.start,
                end=res.evidence.end,
                full_clause=res.evidence.full_clause,
            )
        )

    session.add(
        AuditLog(
            project_id=project.id,
            actor="user",
            action="claim_patch_verified",
            entity_type="claim",
            entity_id=claim.id,
            details={"classification": claim.classification, "subtype": claim.subtype},
        )
    )
    await session.commit()
    reloaded = (
        await session.execute(
            select(Claim).options(selectinload(Claim.evidences)).where(Claim.id == claim.id)
        )
    ).scalar_one()
    return ClaimPatchResponse(
        claim=_claim_orm_to_schema(reloaded),
        gate_status="verified",
        reason=res.reason,
        blocked_suggestion=None,
    )


@router.post("/{project_id}/approve", response_model=VersionRead)
async def approve_baseline(
    body: ApproveRequest,
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> VersionRead:
    """Create an immutable human-approved baseline version (blocked if any conflict is active)."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    idem_key = (idempotency_header or body.idempotency_key or "").strip() or None
    if idem_key:
        existing = await _find_idempotent_audit(
            session, project.id, "approve_idempotency", idem_key
        )
        if existing is not None and existing.entity_id is not None:
            existing_ver = (
                await session.execute(
                    select(Version).where(
                        Version.id == existing.entity_id, Version.project_id == project.id
                    )
                )
            ).scalar_one_or_none()
            if existing_ver is not None:
                return VersionRead.model_validate(existing_ver)

    active_conflicts_count = (
        await session.execute(
            select(func.count(Conflict.id)).where(
                Conflict.project_id == project.id, Conflict.status == "open"
            )
        )
    ).scalar_one()
    if active_conflicts_count > 0:
        raise APIError(
            status_code=409,
            code="active_conflict_blocks_approval",
            message=(
                f"Cannot approve baseline while {active_conflicts_count} active conflict(s) exist."
            ),
            details={"active_conflicts": active_conflicts_count},
        )

    claims = list(
        (
            await session.execute(
                select(Claim)
                .options(selectinload(Claim.evidences))
                .where(Claim.project_id == project.id, Claim.status == "verified")
                .order_by(Claim.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not claims:
        raise APIError(
            status_code=422,
            code="no_claims_to_approve",
            message="Run analysis before approving a baseline.",
        )

    # Verify hypothesis isolation before snapshotting (Invariant 6)
    verification_like = [
        VerificationResult(
            claim_text=c.claim_text,
            dimension=c.dimension,
            classification=c.classification,
            subtype=c.subtype,
            status="verified",
            reason=c.reason or "",
            evidence=None,
        )
        for c in claims
    ]
    assert_no_hypotheses_in_brief_or_snapshot(verification_like)

    def _serialize_claim(c: Claim) -> dict[str, Any]:
        return {
            "id": str(c.id),
            "claim_text": c.claim_text,
            "classification": c.classification,
            "subtype": c.subtype,
            "dimension": c.dimension,
            "reason": c.reason,
            "evidences": [
                {
                    "id": str(ev.id),
                    "message_id": str(ev.message_id),
                    "start": ev.start,
                    "end": ev.end,
                    "full_clause": ev.full_clause,
                }
                for ev in c.evidences
            ],
        }

    confirmed = [
        _serialize_claim(c)
        for c in claims
        if c.classification == "Confirmed" and c.subtype != "Confirmed • Client Duty"
    ]
    client_duties = [_serialize_claim(c) for c in claims if c.subtype == "Confirmed • Client Duty"]
    to_be_confirmed = [
        _serialize_claim(c) for c in claims if c.classification in ("Unclear", "Missing")
    ]

    max_num = (
        await session.execute(
            select(func.coalesce(func.max(Version.number), 0)).where(
                Version.project_id == project.id
            )
        )
    ).scalar_one()

    snapshot: dict[str, Any] = {
        "confirmed_brief": [_serialize_claim(c) for c in claims if c.classification == "Confirmed"],
        "deliverables_checklist": confirmed,
        "client_duties": client_duties,
        "to_be_confirmed": to_be_confirmed,
    }

    version_row = Version(
        project_id=project.id,
        number=int(max_num) + 1,
        snapshot=snapshot,
        approved_at=datetime.now(UTC),
        approved_by=body.approved_by.strip(),
    )
    session.add(version_row)
    await session.flush()

    session.add(
        AuditLog(
            project_id=project.id,
            actor=body.approved_by.strip(),
            action="approve_idempotency" if idem_key else "baseline_approved",
            entity_type="version",
            entity_id=version_row.id,
            details={
                "idempotency_key": idem_key,
                "version_number": version_row.number,
                "to_be_confirmed_count": len(to_be_confirmed),
            },
        )
    )
    await session.commit()
    await session.refresh(version_row)
    return VersionRead.model_validate(version_row)


@router.get("/{project_id}/questions/text", response_model=QuestionsTextResponse)
async def get_questions_text(
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> QuestionsTextResponse:
    """Return formatted copy-ready plain text of ranked open client questions."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    questions = list(
        (
            await session.execute(
                select(Question)
                .where(Question.project_id == project.id, Question.status == "open")
                .order_by(Question.rank.asc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )

    lines: list[str] = []
    for q in questions:
        opts = " / ".join(str(o) for o in q.options)
        lines.append(f"{q.rank}. {q.text}\n   Options: {opts}")

    return QuestionsTextResponse(
        project_id=project.id,
        count=len(questions),
        text="\n\n".join(lines),
    )


@router.delete("/{project_id}", response_model=DeleteProjectResponse)
async def delete_project(
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> DeleteProjectResponse:
    """Delete a project and cascade delete all messages, claims, hypotheses, and baselines."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    await session.execute(delete(Project).where(Project.id == project.id))
    await session.commit()
    return DeleteProjectResponse(deleted=True, id=project.id)
