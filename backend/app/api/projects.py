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
    ImpactAreaRead,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectMetaRead,
    ProjectWorkspaceResponse,
    ProposedChangeRead,
    QuestionsTextResponse,
    ReplyRequest,
    SimulatedScenarioRead,
    SimulateRequest,
    SimulateResponse,
    VersionDiffResponse,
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
from app.llm.client import (
    CallBudget,
    LLMBudgetExhaustedError,
    LLMClient,
    LLMClientError,
    ReplayStore,
)
from app.pipeline.divergence import (
    DecisionDivergence,
    DivergenceResult,
    assert_no_hypotheses_in_brief_or_snapshot,
    generate_divergence,
)
from app.pipeline.extractor import extract_candidates
from app.pipeline.multiturn import (
    compute_version_diff,
    detect_conflicts_with_gemini,
    extract_explicit_dates,
    find_contradictions,
    find_unmapped_sentences,
    generate_eight_area_impact_preview,
    is_explicit_resolution_message,
    is_keep_original_reply,
    merge_contradictions,
)
from app.pipeline.nli import get_nli_model
from app.pipeline.normalizer import (
    NormalizedMessage,
    normalize_message,
    segment_sentences,
)
from app.pipeline.orchestrator import (
    _build_client_context,
    build_question_candidates,
)
from app.pipeline.ranker import rank_and_word_questions, resolve_question_answer
from app.pipeline.verifier import (
    ClaimInput,
    VerificationResult,
    _is_negated,
    verify_claim,
    verify_claims,
)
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
                .where(Question.project_id == project.id, Question.status == "open")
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

    claim_schemas = [
        _claim_orm_to_schema(c) for c in claims if c.status not in ("retired", "resolved")
    ]
    active_claims = [c for c in claim_schemas if c.status == "verified"]

    confirmed = [c for c in active_claims if c.classification == "Confirmed" and c.subtype is None]
    exclusions = [c for c in active_claims if c.subtype == "Confirmed • Exclusion"]
    client_duties = [c for c in active_claims if c.subtype == "Confirmed • Client Duty"]
    to_be_confirmed = [c for c in active_claims if c.classification in ("Unclear", "Missing")]

    open_conflicts = sum(1 for cf in conflicts if cf.status == "open")
    non_conflict_tbc = [c for c in to_be_confirmed if c.subtype != "Unclear • Conflict Flagged"]
    blockers_count = open_conflicts + len(non_conflict_tbc)

    applied_change_ids = {
        str(a.details.get("old_claim_id", ""))
        for a in audit_logs
        if a.action == "proposed_change_applied"
    }
    proposed_changes: list[ProposedChangeRead] = []
    for log_entry in audit_logs:
        if log_entry.action != "proposed_change_created":
            continue
        old_cid = str(log_entry.details.get("old_claim_id", ""))
        if old_cid in applied_change_ids:
            continue
        proposed_changes.append(
            ProposedChangeRead(
                old_claim_id=old_cid,
                old_rule_text=str(log_entry.details.get("old_rule_text", "")),
                new_rule_text=str(log_entry.details.get("new_rule_text", "")),
                status="Proposed",
                source=str(log_entry.details.get("impact_source", "template")),
                impact_preview=[
                    ImpactAreaRead.model_validate(area)
                    for area in log_entry.details.get("impact_preview", [])
                ],
                date_flags=list(log_entry.details.get("date_flags", [])),
            )
        )

    normalized_msgs = [_message_orm_to_normalized(m) for m in messages]
    date_flags = extract_explicit_dates(normalized_msgs)
    template_fallbacks = (
        [
            str(e["template_fallback"])
            for e in (latest_run.errors or [])
            if isinstance(e, dict) and "template_fallback" in e
        ]
        if latest_run
        else []
    )
    has_unverified_nli = any(
        (c.reason or "").startswith("Unverified:") for c in claims
    )
    is_verified_live = bool(
        latest_run
        and latest_run.mode == "live"
        and not template_fallbacks
        and not has_unverified_nli
    )

    return ProjectWorkspaceResponse(
        project=ProjectMetaRead(
            id=project.id,
            title=project.title,
            expires_at=project.expires_at,
            created_at=project.created_at,
        ),
        messages=[MessageRead.model_validate(m) for m in messages],
        latest_run=AnalysisRunRead.model_validate(latest_run) if latest_run else None,
        is_verified_live=is_verified_live,
        template_fallbacks=template_fallbacks,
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
        proposed_changes=proposed_changes,
        date_review_flags=date_flags,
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


async def _run_resumable_initial_analysis(
    *,
    session: AsyncSession,
    project: Project,
    existing_messages: list[Message],
    llm_client: LLMClient,
    idem_key: str | None,
    resume_run: AnalysisRun | None = None,
) -> ProjectWorkspaceResponse:
    """Execute or resume initial analysis stage-by-stage, committing after every step."""
    import time

    t0 = time.monotonic()
    normalized_thread = [_message_orm_to_normalized(m) for m in existing_messages]
    msg_id_by_label = {f"M{m.turn_number}": m.id for m in existing_messages}
    nli_model = get_nli_model()
    budget = CallBudget()

    completed_stages: list[str] = []
    template_fallbacks: list[str] = []
    if resume_run is not None:
        run_row = resume_run
        for err_entry in run_row.errors or []:
            if isinstance(err_entry, dict):
                if isinstance(err_entry.get("completed_stages"), list):
                    completed_stages = [str(s) for s in err_entry["completed_stages"]]
                if isinstance(err_entry.get("template_fallback"), str):
                    template_fallbacks.append(err_entry["template_fallback"])
        run_row.status = "running"
        run_row.errors = []
    else:
        run_row = AnalysisRun(
            project_id=project.id,
            status="running",
            llm_calls=0,
            latency=0.0,
            tokens=0,
            mode=llm_client._settings.llm_mode,  # noqa: SLF001
            errors=[],
        )
        session.add(run_row)
    await session.commit()

    current_stage = "extraction"
    try:
        # Stage 1: Extraction + Verification + Unmapped Sentence Flagging
        if "extraction" not in completed_stages:
            current_stage = "extraction"
            extraction = await extract_candidates(
                messages=normalized_thread,
                llm_client=llm_client,
                budget=budget,
            )
            verification = verify_claims(
                [item.candidate for item in extraction.items],
                normalized_thread,
                nli=nli_model,
            )
            unmapped = find_unmapped_sentences(normalized_thread, verification.verified_claims)
            all_verified = [*verification.verified_claims, *unmapped]

            await session.execute(delete(Claim).where(Claim.project_id == project.id))
            await session.execute(delete(Hypothesis).where(Hypothesis.project_id == project.id))
            await session.execute(delete(Question).where(Question.project_id == project.id))

            for res in all_verified:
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
            for blocked in verification.blocked_suggestions:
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
            run_row.mode = extraction.mode
            run_row.llm_calls = (run_row.llm_calls or 0) + budget.calls_used
            run_row.tokens = (run_row.tokens or 0) + budget.total_tokens
            completed_stages.append("extraction")
            run_row.errors = [{"completed_stages": list(completed_stages)}]
            await session.commit()

        # Reload verified claims from DB (supports resuming from divergence/wording)
        db_claims = list(
            (
                await session.execute(
                    select(Claim)
                    .options(selectinload(Claim.evidences))
                    .where(Claim.project_id == project.id, Claim.status == "verified")
                )
            )
            .scalars()
            .all()
        )
        vr_claims = [
            VerificationResult(
                claim_text=c.claim_text,
                dimension=c.dimension,
                classification=c.classification,
                subtype=c.subtype,
                status="verified",
                reason=c.reason or "",
                evidence=None,
            )
            for c in db_claims
        ]

        # Stage 2: Divergence
        divergence_res: DivergenceResult
        if "divergence" not in completed_stages:
            current_stage = "divergence"
            prev_calls = budget.calls_used
            prev_tokens = budget.total_tokens
            divergence_res = await generate_divergence(
                verified_claims=vr_claims,
                llm_client=llm_client,
                budget=budget,
                nli=nli_model,
            )
            if divergence_res.decisions and not divergence_res.is_verified_live:
                template_fallbacks.append("divergence")
            elif divergence_res.decisions and any(
                d.ratings_source == "fallback" for d in divergence_res.decisions
            ):
                template_fallbacks.append("question_priority")

            await session.execute(delete(Hypothesis).where(Hypothesis.project_id == project.id))
            for dec in divergence_res.decisions:
                for scenario in dec.scenarios:
                    session.add(
                        Hypothesis(
                            project_id=project.id,
                            analysis_run_id=run_row.id,
                            decision_key=dec.decision_key,
                            scenario=scenario.model_dump(),
                        )
                    )
            run_row.llm_calls = (run_row.llm_calls or 0) + (budget.calls_used - prev_calls)
            run_row.tokens = (run_row.tokens or 0) + (budget.total_tokens - prev_tokens)
            completed_stages.append("divergence")
            run_row.errors = [
                {"completed_stages": list(completed_stages)},
                *[{"template_fallback": s} for s in template_fallbacks],
            ]
            await session.commit()
        else:
            # Reconstruct divergence from DB hypotheses for question_wording resume
            from app.pipeline.divergence import ScenarioInterpretation

            db_hyps = list(
                (
                    await session.execute(
                        select(Hypothesis).where(Hypothesis.project_id == project.id)
                    )
                )
                .scalars()
                .all()
            )
            by_key: dict[str, list[ScenarioInterpretation]] = {}
            for h in db_hyps:
                sc = ScenarioInterpretation.model_validate(h.scenario)
                by_key.setdefault(h.decision_key, []).append(sc)
            reconstructed = tuple(
                DecisionDivergence(
                    decision_key=dk,
                    dimension="goals_product",
                    scenarios=tuple(scs),
                    pairwise_differences=(),
                )
                for dk, scs in by_key.items()
            )
            divergence_res = DivergenceResult(
                decisions=reconstructed,
                rejected_scenarios=(),
                mode=llm_client._settings.llm_mode,  # noqa: SLF001
                is_verified_live=False,
                model="resumed",
                calls_used=0,
                tokens=0,
                latency_ms=0.0,
            )

        # Stage 3: Question Ranking & Wording
        if "question_wording" not in completed_stages:
            current_stage = "question_wording"
            prev_calls = budget.calls_used
            prev_tokens = budget.total_tokens
            q_cands = build_question_candidates(
                verified_claims=vr_claims,
                divergence=divergence_res,
            )
            ranking = await rank_and_word_questions(
                candidates=q_cands,
                llm_client=llm_client,
                budget=budget,
                client_context=_build_client_context(vr_claims),
                divergence_is_live=divergence_res.is_verified_live,
            )
            if ranking.questions and not ranking.is_verified_live:
                template_fallbacks.append("question_wording")

            await session.execute(delete(Question).where(Question.project_id == project.id))
            for q in ranking.questions[:5]:
                session.add(
                    Question(
                        project_id=project.id,
                        analysis_run_id=run_row.id,
                        rank=q.rank,
                        text=q.text,
                        options=list(q.options),
                        ratings={**q.ratings, "dimension": q.dimension, "input_type": q.input_type},
                        score=q.score,
                        pairs=list(q.pairs),
                        status=q.status,
                    )
                )
            run_row.llm_calls = (run_row.llm_calls or 0) + (budget.calls_used - prev_calls)
            run_row.tokens = (run_row.tokens or 0) + (budget.total_tokens - prev_tokens)
            completed_stages.append("question_wording")

        run_row.status = "completed"
        run_row.latency = round((run_row.latency or 0.0) + (time.monotonic() - t0), 4)
        run_row.errors = [{"template_fallback": s} for s in dict.fromkeys(template_fallbacks)]
        session.add(
            AuditLog(
                project_id=project.id,
                actor="system",
                action="analyze_idempotency" if idem_key else "analysis_completed",
                entity_type="analysis_run",
                entity_id=run_row.id,
                details={
                    "idempotency_key": idem_key,
                    "mode": run_row.mode,
                    "llm_calls": run_row.llm_calls,
                    "verified_count": len(vr_claims),
                },
            )
        )
        await session.commit()
        return await build_workspace_response(session, project)

    except (LLMClientError, LLMBudgetExhaustedError, TimeoutError) as exc:
        run_row.status = "partial" if completed_stages else "failed"
        run_row.latency = round((run_row.latency or 0.0) + (time.monotonic() - t0), 4)
        run_row.errors = [
            {
                "completed_stages": completed_stages,
                "failed_stage": current_stage,
                "error": str(exc),
            },
            *[{"template_fallback": s} for s in dict.fromkeys(template_fallbacks)],
        ]
        await session.commit()
        status_code = 429 if "rate limit" in str(exc).lower() or "429" in str(exc) else 503
        raise APIError(
            status_code=status_code,
            code="analysis_step_failed",
            message=str(exc),
            details={
                "project_id": str(project.id),
                "failed_stage": current_stage,
                "completed_stages": completed_stages,
                "run_status": run_row.status,
            },
        ) from exc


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

    # Load existing immutable messages & latest run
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
    latest_run = (
        await session.execute(
            select(AnalysisRun)
            .where(AnalysisRun.project_id == project.id)
            .order_by(AnalysisRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    resume_run: AnalysisRun | None = None
    if body.raw_text is not None:
        if existing_messages:
            if (
                latest_run is not None
                and latest_run.status in ("partial", "failed")
                and body.raw_text.strip() == existing_messages[0].raw_text.strip()
            ):
                resume_run = latest_run
            else:
                raise APIError(
                    status_code=409,
                    code="project_already_has_message",
                    message=(
                        "This project already has an initial message. "
                        "Create a new project or use /reply for follow-up turns."
                    ),
                )
        else:
            norm = normalize_message(body.raw_text, turn_number=1, sender=body.sender)
            msg_row = Message(
                project_id=project.id,
                turn_number=norm.turn_number,
                sender=norm.sender,
                raw_text=norm.text,
                char_length=norm.char_length,
            )
            session.add(msg_row)
            await session.commit()
            existing_messages.append(msg_row)
    elif latest_run is not None and latest_run.status in ("partial", "failed"):
        resume_run = latest_run

    if not existing_messages:
        raise APIError(
            status_code=422,
            code="no_messages",
            message="Provide raw_text or add at least one message before analyzing.",
        )

    return await _run_resumable_initial_analysis(
        session=session,
        project=project,
        existing_messages=existing_messages,
        llm_client=llm_client,
        idem_key=idem_key,
        resume_run=resume_run,
    )


@router.post("/{project_id}/retry", response_model=ProjectWorkspaceResponse)
async def retry_project_analysis(
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
) -> ProjectWorkspaceResponse:
    """Resume a partial or failed analysis run from its failed step."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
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
    if not existing_messages:
        raise APIError(
            status_code=422,
            code="no_messages",
            message="No saved message found to retry.",
        )
    latest_run = (
        await session.execute(
            select(AnalysisRun)
            .where(AnalysisRun.project_id == project.id)
            .order_by(AnalysisRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_run is not None and latest_run.status == "completed":
        return await build_workspace_response(session, project)

    return await _run_resumable_initial_analysis(
        session=session,
        project=project,
        existing_messages=existing_messages,
        llm_client=llm_client,
        idem_key=None,
        resume_run=latest_run,
    )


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
            select(Claim)
            .options(selectinload(Claim.evidences))
            .where(Claim.id == claim.id, Claim.project_id == project.id)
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

    if not body.reviewed_flagged_items or not body.confirmed_latest_reply:
        raise APIError(
            status_code=400,
            code="confirmation_required",
            message=(
                "Confirm you have reviewed all flagged items and read the latest client reply "
                "before approving."
            ),
        )

    latest_run_check = (
        await session.execute(
            select(AnalysisRun)
            .where(AnalysisRun.project_id == project.id)
            .order_by(AnalysisRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_run_check is not None and latest_run_check.status != "completed":
        raise APIError(
            status_code=409,
            code="incomplete_analysis",
            message=(
                "Cannot approve baseline while analysis has incomplete or failed steps. "
                "Retry the failed step first."
            ),
        )

    open_conflicts = list(
        (
            await session.execute(
                select(Conflict).where(Conflict.project_id == project.id, Conflict.status == "open")
            )
        )
        .scalars()
        .all()
    )
    pending_proposals = list(
        (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.project_id == project.id,
                    AuditLog.action == "proposed_change_created",
                )
            )
        )
        .scalars()
        .all()
    )
    applied_old_ids = {
        str(a.details.get("old_claim_id", ""))
        for a in (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.project_id == project.id,
                    AuditLog.action == "proposed_change_applied",
                )
            )
        )
        .scalars()
        .all()
    }
    unapplied_proposals = [
        p
        for p in pending_proposals
        if str(p.details.get("old_claim_id", "")) not in applied_old_ids
    ]

    if open_conflicts:
        if body.resolve_proposed_changes and unapplied_proposals:
            for proposal in unapplied_proposals:
                old_cid_str = str(proposal.details.get("old_claim_id", ""))
                if old_cid_str:
                    old_claim = (
                        await session.execute(
                            select(Claim).where(
                                Claim.id == uuid.UUID(old_cid_str),
                                Claim.project_id == project.id,
                            )
                        )
                    ).scalar_one_or_none()
                    if old_claim is not None:
                        old_claim.status = "retired"
                session.add(
                    AuditLog(
                        project_id=project.id,
                        actor=body.approved_by.strip(),
                        action="proposed_change_applied",
                        entity_type="claim",
                        entity_id=uuid.UUID(old_cid_str) if old_cid_str else None,
                        details={"old_claim_id": old_cid_str},
                    )
                )

            for cf in open_conflicts:
                cf.status = "resolved"
                cf.resolution_note = f"Resolved on baseline approval by {body.approved_by.strip()}"

            conflict_claims = (
                (
                    await session.execute(
                        select(Claim).where(
                            Claim.project_id == project.id,
                            Claim.subtype == "Unclear • Conflict Flagged",
                        )
                    )
                )
                .scalars()
                .all()
            )
            for cc in conflict_claims:
                cc.status = "resolved"

            proposed_claims = (
                (
                    await session.execute(
                        select(Claim).where(
                            Claim.project_id == project.id,
                            Claim.status == "proposed",
                        )
                    )
                )
                .scalars()
                .all()
            )
            for pc in proposed_claims:
                pc.status = "verified"
            await session.flush()
        else:
            raise APIError(
                status_code=409,
                code="active_conflict_blocks_approval",
                message=(
                    f"Cannot approve baseline while {len(open_conflicts)} active conflict(s) exist."
                ),
                details={"active_conflicts": len(open_conflicts)},
            )

    uncertain_logs = list(
        (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.project_id == project.id,
                    AuditLog.action.in_(
                        ["conflict_check_uncertain", "conflict_check_uncertain_reviewed"]
                    ),
                )
                .order_by(AuditLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    pending_uncertain_reasons: list[str] = []
    for u_log in uncertain_logs:
        if u_log.action == "conflict_check_uncertain":
            pending_uncertain_reasons.extend(
                str(r) for r in (u_log.details or {}).get("reasons", [])
            )
        else:
            pending_uncertain_reasons.clear()
    if pending_uncertain_reasons:
        if body.reviewed_uncertain_reply:
            session.add(
                AuditLog(
                    project_id=project.id,
                    actor=body.approved_by.strip(),
                    action="conflict_check_uncertain_reviewed",
                    entity_type="project",
                    entity_id=project.id,
                    details={"acknowledged_reasons": pending_uncertain_reasons},
                )
            )
            await session.flush()
        else:
            raise APIError(
                status_code=409,
                code="conflict_check_uncertain",
                message=(
                    "Approval blocked: a conflict check failed, was skipped, or was uncertain. "
                    "Please review the client reply before approving."
                ),
                details={"reasons": pending_uncertain_reasons},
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


@router.post("/{project_id}/reply", response_model=ProjectWorkspaceResponse)
async def reply_to_project(
    body: ReplyRequest,
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
    idempotency_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProjectWorkspaceResponse:
    """Ingest a follow-up message (M2, M3, M4...), map answers, detect conflicts, and update Qs."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    idem_key = (idempotency_header or body.idempotency_key or "").strip() or None
    if idem_key:
        existing = await _find_idempotent_audit(session, project.id, "reply_idempotency", idem_key)
        if existing is not None:
            return await build_workspace_response(session, project)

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
    if not existing_messages:
        raise APIError(
            status_code=422,
            code="no_initial_message",
            message="Analyze an initial message before submitting a reply.",
        )

    next_turn = existing_messages[-1].turn_number + 1
    new_norm = normalize_message(body.raw_text, turn_number=next_turn, sender=body.sender)
    new_msg_row = Message(
        project_id=project.id,
        turn_number=new_norm.turn_number,
        sender=new_norm.sender,
        raw_text=new_norm.text,
        char_length=new_norm.char_length,
    )
    session.add(new_msg_row)
    run_row = AnalysisRun(
        project_id=project.id,
        status="running",
        llm_calls=0,
        latency=0.0,
        tokens=0,
        mode=llm_client._settings.llm_mode,  # noqa: SLF001
        errors=[],
    )
    session.add(run_row)
    # Commit client reply message FIRST so nothing is ever lost even if LLM fails
    await session.commit()

    # 1. Apply explicit answers mapped to open questions ("Not sure" leaves open)
    if body.question_answers:
        answer_map = {qa.question_id: qa.answer for qa in body.question_answers}
        existing_qs = (
            (
                await session.execute(
                    select(Question).where(
                        Question.project_id == project.id,
                        Question.id.in_(list(answer_map.keys())),
                    )
                )
            )
            .scalars()
            .all()
        )
        for q_row in existing_qs:
            q_row.status = resolve_question_answer(answer_map[q_row.id])

    # 2. Extract and run Verification Gate on the new message
    budget = CallBudget()
    nli_model = get_nli_model()
    try:
        extraction = await extract_candidates(
            messages=[new_norm],
            llm_client=llm_client,
            budget=budget,
        )
    except (LLMClientError, LLMBudgetExhaustedError, TimeoutError) as exc:
        run_row.status = "failed"
        run_row.errors = [{"failed_stage": "extraction", "error": str(exc)}]
        await session.commit()
        status_code = 429 if "rate limit" in str(exc).lower() or "429" in str(exc) else 503
        raise APIError(
            status_code=status_code,
            code="reply_step_failed",
            message=str(exc),
            details={"project_id": str(project.id), "failed_stage": "extraction"},
        ) from exc

    verification = verify_claims(
        [item.candidate for item in extraction.items],
        [new_norm],
        nli=nli_model,
    )
    run_row.mode = extraction.mode
    run_row.llm_calls = budget.calls_used
    run_row.latency = extraction.latency_ms / 1000.0
    run_row.tokens = budget.total_tokens

    for blocked in verification.blocked_suggestions:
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

    # 3. Compare newly verified claims against earlier Confirmed facts/exclusions + latest baseline
    prior_claims = list(
        (
            await session.execute(
                select(Claim)
                .options(selectinload(Claim.evidences))
                .where(Claim.project_id == project.id, Claim.status == "verified")
            )
        )
        .scalars()
        .all()
    )
    latest_version = (
        await session.execute(
            select(Version)
            .where(Version.project_id == project.id)
            .order_by(Version.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    comparison_pool: list[dict[str, Any]] = []
    seen_comp_ev: set[str] = set()
    for pc in prior_claims:
        if pc.classification != "Confirmed" or not pc.evidences:
            continue
        ev0 = pc.evidences[0]
        seen_comp_ev.add(str(ev0.id))
        comparison_pool.append(
            {
                "claim_id": str(pc.id),
                "claim_text": pc.claim_text,
                "full_clause": ev0.full_clause,
                "is_exclusion": pc.subtype == "Confirmed • Exclusion",
                "dimension": pc.dimension,
                "evidence_id": str(ev0.id),
            }
        )
    if latest_version is not None:
        for b_item in latest_version.snapshot.get("confirmed_brief", []):
            evs = b_item.get("evidences", [])
            if not evs:
                continue
            ev_id = str(evs[0].get("id", ""))
            if not ev_id or ev_id in seen_comp_ev:
                continue
            seen_comp_ev.add(ev_id)
            comparison_pool.append(
                {
                    "claim_id": str(b_item.get("id", "")),
                    "claim_text": str(b_item.get("claim_text", "")),
                    "full_clause": str(evs[0].get("full_clause", "")),
                    "is_exclusion": b_item.get("subtype") == "Confirmed • Exclusion",
                    "dimension": str(b_item.get("dimension", "goals_product")),
                    "evidence_id": ev_id,
                }
            )

    new_verified_only = [
        r for r in verification.verified_claims if r.status == "verified" and r.evidence is not None
    ]
    local_contradictions = find_contradictions(
        existing_claims=comparison_pool,
        new_results=new_verified_only,
        nli=nli_model,
    )
    gemini_contradictions: list[Any] = []
    conflict_uncertain_reasons: list[str] = []
    keep_original_for_pool = is_keep_original_reply(
        new_norm.text, has_open_conflicts=bool(comparison_pool)
    )
    if comparison_pool and not keep_original_for_pool:
        if not nli_model.is_available:
            conflict_uncertain_reasons.append(
                "Local NLI conflict check was skipped because the NLI model is unavailable."
            )
        if llm_client._settings.llm_mode == "live":  # noqa: SLF001
            if budget.remaining <= 0:
                conflict_uncertain_reasons.append(
                    "Gemini conflict check was skipped because the LLM call budget was exhausted."
                )
            else:
                gemini_status: dict[str, Any] = {}
                try:
                    gemini_contradictions = await detect_conflicts_with_gemini(
                        existing_claims=comparison_pool,
                        new_message=new_norm,
                        new_results=new_verified_only,
                        llm_client=llm_client,
                        budget=budget,
                        status_out=gemini_status,
                    )
                    if gemini_status.get("uncertain"):
                        conflict_uncertain_reasons.append(
                            str(
                                gemini_status.get("uncertain_reason")
                                or "Gemini conflict check reported uncertainty."
                            )
                        )
                except (LLMClientError, LLMBudgetExhaustedError, TimeoutError) as exc:
                    gemini_contradictions = []
                    conflict_uncertain_reasons.append(
                        f"Gemini conflict check failed: {exc}"
                    )
    contradictions = merge_contradictions(local_contradictions, gemini_contradictions)
    if conflict_uncertain_reasons and not contradictions:
        session.add(
            AuditLog(
                project_id=project.id,
                actor="system",
                action="conflict_check_uncertain",
                entity_type="message",
                entity_id=new_msg_row.id,
                details={"reasons": conflict_uncertain_reasons},
            )
        )

    # Flag any non-trivial client sentence in this reply that produced no verified claim
    if not is_keep_original_reply(new_norm.text, has_open_conflicts=True):
        unmapped_reply = find_unmapped_sentences([new_norm], new_verified_only)
        new_verified_only = [*new_verified_only, *unmapped_reply]
    flagged_dates = extract_explicit_dates([new_norm])
    for d_flag in flagged_dates:
        session.add(
            AuditLog(
                project_id=project.id,
                actor="system",
                action="date_flagged_for_review",
                entity_type="message",
                entity_id=new_msg_row.id,
                details=d_flag,
            )
        )

    open_conflicts = list(
        (
            await session.execute(
                select(Conflict).where(Conflict.project_id == project.id, Conflict.status == "open")
            )
        )
        .scalars()
        .all()
    )
    keep_original = is_keep_original_reply(
        new_norm.text,
        has_open_conflicts=bool(open_conflicts),
    )
    explicit_resolution = is_explicit_resolution_message(
        new_norm.text,
        has_open_conflicts=bool(open_conflicts),
    )

    conflicting_claim_keys: set[tuple[str, int, int]] = set()
    conflicted_dims: set[str] = set()
    answered_conflict_ids: set[uuid.UUID] = set()

    if keep_original and open_conflicts:
        for cf in open_conflicts:
            cf.status = "resolved"
            orig_claim = (
                await session.execute(
                    select(Claim)
                    .join(Evidence, Evidence.claim_id == Claim.id)
                    .where(Evidence.id == cf.evidence_a_id, Claim.project_id == project.id)
                )
            ).scalar_one_or_none()
            if orig_claim is not None:
                orig_claim.classification = "Confirmed"
                orig_claim.subtype = (
                    "Confirmed • Exclusion" if _is_negated(orig_claim.claim_text) else None
                )
                orig_claim.reason = "Restored after client confirmed original rule."
            conf_claim = (
                await session.execute(
                    select(Claim)
                    .join(Evidence, Evidence.claim_id == Claim.id)
                    .where(Evidence.id == cf.evidence_b_id, Claim.project_id == project.id)
                )
            ).scalar_one_or_none()
            if conf_claim is not None and conf_claim.subtype == "Unclear • Conflict Flagged":
                conf_claim.status = "retired"
        for pc in prior_claims:
            if (
                pc.subtype == "Unclear • Conflict Flagged"
                and pc.claim_text.startswith("Conflict:")
            ):
                pc.status = "retired"
        session.add(
            AuditLog(
                project_id=project.id,
                actor="system",
                action="conflict_resolved_keep_original",
                entity_type="message",
                entity_id=new_msg_row.id,
                details={"resolved_count": len(open_conflicts)},
            )
        )
    elif explicit_resolution and (contradictions or open_conflicts):
        answered_conflict_ids.update(cf.id for cf in open_conflicts)
        # SPEC 8: Create ProposedChange with 8-area preview; retire old rule ONLY on approval
        if contradictions:
            target_old_id = contradictions[0].old_claim_id
            old_rule_text = contradictions[0].old_quote
        else:
            first_cf = open_conflicts[0]
            old_ev_claim = (
                await session.execute(
                    select(Claim)
                    .join(Evidence, Evidence.claim_id == Claim.id)
                    .where(Evidence.id == first_cf.evidence_a_id)
                )
            ).scalar_one_or_none()
            target_old_id = str(old_ev_claim.id) if old_ev_claim else ""
            old_rule_text = old_ev_claim.claim_text if old_ev_claim else "Earlier conflicting rule"

        new_rule_summary = "; ".join(r.claim_text for r in new_verified_only) or new_norm.text
        verified_fact_texts = [
            pc.claim_text for pc in prior_claims if pc.classification == "Confirmed"
        ]
        impact_preview, impact_source = await generate_eight_area_impact_preview(
            old_rule_text=old_rule_text,
            new_rule_text=new_rule_summary,
            verified_facts=verified_fact_texts,
            flagged_dates=flagged_dates,
            llm_client=llm_client,
            budget=budget,
        )
        if impact_source == "template":
            run_row.errors = [
                *list(run_row.errors or []),
                {"template_fallback": "impact_preview"},
            ]
        run_row.llm_calls = budget.calls_used
        run_row.tokens = budget.total_tokens
        session.add(
            AuditLog(
                project_id=project.id,
                actor="system",
                action="proposed_change_created",
                entity_type="claim",
                entity_id=uuid.UUID(target_old_id) if target_old_id else None,
                details={
                    "old_claim_id": target_old_id,
                    "old_rule_text": old_rule_text,
                    "new_rule_text": new_rule_summary,
                    "impact_source": impact_source,
                    "impact_preview": impact_preview,
                    "date_flags": flagged_dates,
                },
            )
        )
        # Store proposed claims (activated only upon human approval)
        for res in new_verified_only:
            assert res.evidence is not None
            p_claim = Claim(
                project_id=project.id,
                analysis_run_id=run_row.id,
                claim_text=res.claim_text,
                classification=res.classification or "Confirmed",
                subtype=res.subtype,
                dimension=res.dimension,
                status="proposed",
                nli_score=res.nli_score,
                nli_label=res.nli_label,
                reason=res.reason,
                version=1,
            )
            session.add(p_claim)
            await session.flush()
            session.add(
                Evidence(
                    claim_id=p_claim.id,
                    message_id=new_msg_row.id,
                    start=res.evidence.start,
                    end=res.evidence.end,
                    full_clause=res.evidence.full_clause,
                )
            )
    else:
        for contr in contradictions:
            ev_new_res = contr.new_result.evidence
            assert ev_new_res is not None
            conflicting_claim_keys.add(
                (contr.new_result.claim_text, ev_new_res.start, ev_new_res.end)
            )
            conflicted_dims.add(contr.new_result.dimension)

            conflict_claim = Claim(
                project_id=project.id,
                analysis_run_id=run_row.id,
                claim_text=(f"Conflict: {contr.old_claim_text} vs. {contr.new_result.claim_text}"),
                classification="Unclear",
                subtype="Unclear • Conflict Flagged",
                dimension=contr.new_result.dimension,
                status="verified",
                nli_score=contr.new_result.nli_score,
                nli_label="contradiction",
                reason=contr.reason,
                version=1,
            )
            session.add(conflict_claim)
            await session.flush()

            new_ev_row = Evidence(
                claim_id=conflict_claim.id,
                message_id=new_msg_row.id,
                start=ev_new_res.start,
                end=ev_new_res.end,
                full_clause=ev_new_res.full_clause,
            )
            session.add(new_ev_row)
            await session.flush()

            session.add(
                Conflict(
                    project_id=project.id,
                    evidence_a_id=uuid.UUID(contr.old_evidence_id),
                    evidence_b_id=new_ev_row.id,
                    status="open",
                )
            )
            old_claim_row = next(
                (pc for pc in prior_claims if str(pc.id) == contr.old_claim_id),
                None,
            )
            if old_claim_row is not None:
                old_claim_row.classification = "Unclear"
                old_claim_row.subtype = "Unclear • Conflict Flagged"
                old_claim_row.reason = contr.reason

        resolved_dims: set[str] = set()
        for res in new_verified_only:
            assert res.evidence is not None
            key = (res.claim_text, res.evidence.start, res.evidence.end)
            if key in conflicting_claim_keys:
                continue
            c_row = Claim(
                project_id=project.id,
                analysis_run_id=run_row.id,
                claim_text=res.claim_text,
                classification=res.classification or "Confirmed",
                subtype=res.subtype,
                dimension=res.dimension,
                status="verified",
                nli_score=res.nli_score,
                nli_label=res.nli_label,
                reason=res.reason,
                version=1,
            )
            session.add(c_row)
            await session.flush()
            session.add(
                Evidence(
                    claim_id=c_row.id,
                    message_id=new_msg_row.id,
                    start=res.evidence.start,
                    end=res.evidence.end,
                    full_clause=res.evidence.full_clause,
                )
            )
            if res.classification == "Confirmed" and res.dimension not in conflicted_dims:
                resolved_dims.add(res.dimension)

        # Auto-resolve open Unclear/Missing claims & Questions covered by confirmed reply facts
        if resolved_dims:
            for pc in prior_claims:
                if (
                    pc.classification in ("Unclear", "Missing")
                    and pc.subtype != "Unclear • Conflict Flagged"
                    and pc.dimension in resolved_dims
                ):
                    pc.status = "resolved"
                # Dashboard actions in features_actions also clarify pages_screens ambiguity
                if (
                    pc.classification in ("Unclear", "Missing")
                    and pc.dimension == "pages_screens"
                    and "features_actions" in resolved_dims
                ):
                    pc.status = "resolved"

            open_qs = (
                (
                    await session.execute(
                        select(Question).where(
                            Question.project_id == project.id, Question.status == "open"
                        )
                    )
                )
                .scalars()
                .all()
            )
            for q_row in open_qs:
                q_dim = str(q_row.ratings.get("dimension", ""))
                if q_dim in resolved_dims:
                    q_row.status = "resolved"

    await session.flush()

    # 4. Regenerate scenarios & open questions via Gemini within the 4-call budget
    remaining_active_claims = list(
        (
            await session.execute(
                select(Claim)
                .options(selectinload(Claim.evidences))
                .where(Claim.project_id == project.id, Claim.status == "verified")
            )
        )
        .scalars()
        .all()
    )
    active_conflicts_rows = list(
        (
            await session.execute(
                select(Conflict).where(Conflict.project_id == project.id, Conflict.status == "open")
            )
        )
        .scalars()
        .all()
    )
    # Exclude conflicts already answered by a pending ProposedChange ("Awaiting your approval")
    pending_prop_logs = list(
        (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.project_id == project.id,
                    AuditLog.action.in_(["proposed_change_created", "proposed_change_applied"]),
                )
            )
        )
        .scalars()
        .all()
    )
    applied_prop_ids = {
        str(lg.details.get("old_claim_id", ""))
        for lg in pending_prop_logs
        if lg.action == "proposed_change_applied"
    }
    pending_prop_old_ids = {
        str(lg.details.get("old_claim_id", ""))
        for lg in pending_prop_logs
        if lg.action == "proposed_change_created"
        and str(lg.details.get("old_claim_id", "")) not in applied_prop_ids
    }
    unanswered_conflicts: list[Conflict] = []
    for cf in active_conflicts_rows:
        if cf.id in answered_conflict_ids:
            continue
        if pending_prop_old_ids:
            ev_a_claim = (
                await session.execute(
                    select(Claim)
                    .join(Evidence, Evidence.claim_id == Claim.id)
                    .where(Evidence.id == cf.evidence_a_id, Claim.project_id == project.id)
                )
            ).scalar_one_or_none()
            if ev_a_claim is not None and str(ev_a_claim.id) in pending_prop_old_ids:
                continue
        unanswered_conflicts.append(cf)

    conflict_q_tuples: list[tuple[str, str, Any]] = []
    for idx, _cf in enumerate(unanswered_conflicts, start=1):
        c_claim = next(
            (c for c in remaining_active_claims if c.subtype == "Unclear • Conflict Flagged"),
            None,
        )
        conflict_q_tuples.append(
            (
                f"conflict_{idx}",
                c_claim.claim_text if c_claim else "Resolve active scope conflict.",
                c_claim.dimension if c_claim else "features_actions",
            )
        )

    all_conflicts_answered = len(active_conflicts_rows) > 0 and len(unanswered_conflicts) == 0
    vr_list = [
        VerificationResult(
            claim_text=c.claim_text,
            dimension=c.dimension,
            classification=c.classification,
            subtype=c.subtype,
            status="verified",
            reason=c.reason or "",
            evidence=None,
        )
        for c in remaining_active_claims
        if not (all_conflicts_answered and c.subtype == "Unclear • Conflict Flagged")
    ]
    if budget.remaining > 0:
        try:
            div_result = await generate_divergence(
                verified_claims=vr_list,
                llm_client=llm_client,
                budget=budget,
                nli=nli_model,
            )
        except LLMClientError:
            if llm_client._settings.llm_mode != "replay":  # noqa: SLF001
                raise
            div_result = await generate_divergence(
                verified_claims=[],
                llm_client=llm_client,
                budget=budget,
            )
        if div_result.decisions and not div_result.is_verified_live:
            run_row.errors = [
                *list(run_row.errors or []),
                {"template_fallback": "divergence"},
            ]
        elif div_result.decisions and any(
            d.ratings_source == "fallback" for d in div_result.decisions
        ):
            run_row.errors = [
                *list(run_row.errors or []),
                {"template_fallback": "question_priority"},
            ]
        await session.execute(delete(Hypothesis).where(Hypothesis.project_id == project.id))
        for dec in div_result.decisions:
            for sc in dec.scenarios:
                session.add(
                    Hypothesis(
                        project_id=project.id,
                        analysis_run_id=run_row.id,
                        decision_key=dec.decision_key,
                        scenario=sc.model_dump(mode="json"),
                    )
                )
    else:
        div_result = await generate_divergence(
            verified_claims=[],
            llm_client=llm_client,
            budget=budget,
        )

    q_cands = build_question_candidates(
        verified_claims=vr_list,
        divergence=div_result,
        active_conflicts=conflict_q_tuples,
    )
    if q_cands:
        client_ctx = "\n".join(
            f"- [{c.subtype or c.classification}] ({c.dimension}) {c.claim_text}"
            for c in remaining_active_claims[:20]
        )
        ranked = await rank_and_word_questions(
            candidates=q_cands,
            llm_client=llm_client,
            budget=budget,
            client_context=client_ctx,
            divergence_is_live=div_result.is_verified_live,
        )
        if ranked.questions and not ranked.is_verified_live:
            run_row.errors = [
                *list(run_row.errors or []),
                {"template_fallback": "question_wording"},
            ]
        await session.execute(
            delete(Question).where(Question.project_id == project.id, Question.status == "open")
        )
        for rq in ranked.questions[:5]:
            session.add(
                Question(
                    project_id=project.id,
                    analysis_run_id=run_row.id,
                    rank=rq.rank,
                    text=rq.text,
                    options=list(rq.options),
                    ratings={**rq.ratings, "dimension": rq.dimension, "input_type": rq.input_type},
                    score=rq.score,
                    pairs=list(rq.pairs),
                    status="open",
                )
            )
    else:
        await session.execute(
            delete(Question).where(Question.project_id == project.id, Question.status == "open")
        )
    run_row.status = "completed"
    run_row.llm_calls = budget.calls_used
    run_row.tokens = budget.total_tokens

    session.add(
        AuditLog(
            project_id=project.id,
            actor="system",
            action="reply_idempotency" if idem_key else "reply_processed",
            entity_type="message",
            entity_id=new_msg_row.id,
            details={
                "idempotency_key": idem_key,
                "turn_number": new_norm.turn_number,
                "contradictions_count": len(contradictions),
                "explicit_resolution": explicit_resolution,
            },
        )
    )
    await session.commit()
    return await build_workspace_response(session, project)


@router.get("/{project_id}/diff/{v1}/{v2}", response_model=VersionDiffResponse)
async def diff_versions(
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    v1: Annotated[int, ApiPath(ge=1)],
    v2: Annotated[int, ApiPath(ge=1)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> VersionDiffResponse:
    """Compare two immutable baseline versions v1 and v2."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )
    ver1 = (
        await session.execute(
            select(Version).where(Version.project_id == project.id, Version.number == v1)
        )
    ).scalar_one_or_none()
    ver2 = (
        await session.execute(
            select(Version).where(Version.project_id == project.id, Version.number == v2)
        )
    ).scalar_one_or_none()
    if ver1 is None or ver2 is None:
        raise APIError(
            status_code=404,
            code="version_not_found",
            message=f"Baseline version v{v1} or v{v2} not found.",
        )

    added, removed, changed = compute_version_diff(ver1.snapshot, ver2.snapshot)
    return VersionDiffResponse(
        project_id=project.id,
        from_version=v1,
        to_version=v2,
        added_claims=added,
        removed_claims=removed,
        changed_claims=changed,
    )


@router.post("/{project_id}/simulate", response_model=SimulateResponse)
async def simulate_answers(
    body: SimulateRequest,
    project_id: Annotated[uuid.UUID, ApiPath(...)],
    raw_token: Annotated[str, Depends(extract_bearer_or_header_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SimulateResponse:
    """Deterministically simulate answer impact using stored scenarios (no LLM, no DB writes)."""
    project = await load_authorized_project(
        session=session, project_id=project_id, raw_token=raw_token
    )

    hypotheses = list(
        (
            await session.execute(
                select(Hypothesis)
                .where(Hypothesis.project_id == project.id)
                .order_by(Hypothesis.decision_key.asc())
            )
        )
        .scalars()
        .all()
    )
    open_questions = list(
        (
            await session.execute(
                select(Question)
                .where(Question.project_id == project.id, Question.status == "open")
                .order_by(Question.rank.asc())
            )
        )
        .scalars()
        .all()
    )
    confirmed_claims = list(
        (
            await session.execute(
                select(Claim).where(
                    Claim.project_id == project.id,
                    Claim.status == "verified",
                    Claim.classification == "Confirmed",
                )
            )
        )
        .scalars()
        .all()
    )
    confirmed_text_set = {c.claim_text.strip().lower() for c in confirmed_claims}

    # Index stored hypotheses by decision_key -> ordered tier scenarios
    by_decision: dict[str, list[dict[str, Any]]] = {}
    for h in hypotheses:
        by_decision.setdefault(h.decision_key, []).append(h.scenario)

    selected: list[SimulatedScenarioRead] = []
    selected_keys: set[tuple[str, str]] = set()

    # 1. Explicit decision_tiers selection (e.g. {"admin_dashboard": "Comprehensive"})
    for decision_key, desired_tier in sorted(body.decision_tiers.items()):
        for sc in by_decision.get(decision_key, []):
            tier_val = str(sc.get("tier", ""))
            if tier_val.lower() == desired_tier.strip().lower():
                k = (decision_key, tier_val)
                if k not in selected_keys:
                    selected_keys.add(k)
                    selected.append(
                        SimulatedScenarioRead(
                            decision_key=decision_key,
                            tier=tier_val,
                            summary=str(sc.get("summary", "")),
                            core_features=[str(x) for x in sc.get("core_features", [])],
                            permissions=[str(x) for x in sc.get("permissions", [])],
                            external_dependencies=[
                                str(x) for x in sc.get("external_dependencies", [])
                            ],
                            architecture_and_db=[
                                str(x) for x in sc.get("architecture_and_db", [])
                            ],
                            testing=[str(x) for x in sc.get("testing", [])],
                            complexity=str(sc.get("complexity", "low")),
                            risk=str(sc.get("risk", "")),
                        )
                    )

    # 2. Match question answers to open questions & stored scenarios
    answer_by_qid = {qa.question_id: qa.answer for qa in body.answers}
    unresolved_qids: list[uuid.UUID] = []

    for q in open_questions:
        ans = answer_by_qid.get(q.id)
        if ans is None or resolve_question_answer(ans) == "open":
            unresolved_qids.append(q.id)
            continue

        ans_low = ans.strip().lower()
        # Match against stored scenarios by token overlap
        ans_tokens = {tok for tok in ans_low.replace("/", " ").split() if len(tok) > 2}
        best_match: tuple[int, str, dict[str, Any]] | None = None
        for dec_key, sc_list in by_decision.items():
            for sc in sc_list:
                blob = " ".join(
                    [
                        str(sc.get("summary", "")),
                        str(sc.get("tier", "")),
                        " ".join(str(f) for f in sc.get("core_features", [])),
                    ]
                ).lower()
                overlap = sum(1 for tok in ans_tokens if tok in blob)
                if overlap > 0 and (best_match is None or overlap > best_match[0]):
                    best_match = (overlap, dec_key, sc)

        if best_match is not None:
            _, dec_key, sc = best_match
            tier_val = str(sc.get("tier", ""))
            k = (dec_key, tier_val)
            if k not in selected_keys:
                selected_keys.add(k)
                selected.append(
                    SimulatedScenarioRead(
                        decision_key=dec_key,
                        tier=tier_val,
                        summary=str(sc.get("summary", "")),
                        core_features=[str(x) for x in sc.get("core_features", [])],
                        permissions=[str(x) for x in sc.get("permissions", [])],
                        external_dependencies=[
                            str(x) for x in sc.get("external_dependencies", [])
                        ],
                        architecture_and_db=[str(x) for x in sc.get("architecture_and_db", [])],
                        testing=[str(x) for x in sc.get("testing", [])],
                        complexity=str(sc.get("complexity", "low")),
                        risk=str(sc.get("risk", "")),
                    )
                )

    # Aggregate net-new deltas against already confirmed scope
    added_features: list[str] = []
    added_permissions: list[str] = []
    added_dependencies: list[str] = []
    complexity_rank = {"low": 1, "medium": 2, "high": 3}
    highest_complexity = "low"

    for sim_sc in selected:
        for feat in sim_sc.core_features:
            if feat.strip().lower() not in confirmed_text_set and feat not in added_features:
                added_features.append(feat)
        for perm in sim_sc.permissions:
            if perm not in added_permissions:
                added_permissions.append(perm)
        for dep in sim_sc.external_dependencies:
            if dep not in added_dependencies:
                added_dependencies.append(dep)
        if complexity_rank.get(sim_sc.complexity, 0) > complexity_rank.get(highest_complexity, 0):
            highest_complexity = sim_sc.complexity

    return SimulateResponse(
        project_id=project.id,
        selected_scenarios=selected,
        added_features=added_features,
        added_permissions=added_permissions,
        added_dependencies=added_dependencies,
        highest_complexity=highest_complexity,
        remaining_open_questions=len(unresolved_qids),
        unresolved_question_ids=unresolved_qids,
    )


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
