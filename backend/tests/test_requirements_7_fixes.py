"""Failing-first tests (with real NLI + Postgres) for Requirements 1-7."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.models import Project
from app.llm.client import LLMClient
from app.main import create_app
from app.pipeline.multiturn import find_contradictions
from app.pipeline.nli import get_nli_model
from app.pipeline.normalizer import normalize_message
from app.pipeline.orchestrator import build_question_candidates
from app.pipeline.ranker import QuestionCandidate, rank_and_word_questions
from app.pipeline.verifier import ClaimInput, verify_claim

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)


class _ScriptedInvoker:
    def __init__(self, responses: list[tuple[str, int]]) -> None:
        self._responses = responses
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[Any],
        timeout_seconds: float,
    ) -> tuple[str, int]:
        self.calls.append({"model": model, "user_content": user_content})
        return self._responses.pop(0)


@pytest_asyncio.fixture
async def api_client() -> AsyncGenerator[
    tuple[httpx.AsyncClient, list[tuple[str, int]], list[uuid.UUID]], None
]:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    responses: list[tuple[str, int]] = []
    invoker = _ScriptedInvoker(responses)
    settings = Settings(
        llm_mode="live",
        gemini_api_key="test-key-not-real",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_model="gemini-3.1-flash-lite",
    )
    app.dependency_overrides[get_llm_client] = lambda: LLMClient(
        settings=settings,
        invoker=invoker,
    )
    created_ids: list[uuid.UUID] = []
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            yield client, responses, created_ids
    finally:
        app.dependency_overrides.clear()
        engine = create_async_engine(TEST_DATABASE_URL, future=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                for pid in created_ids:
                    await session.execute(delete(Project).where(Project.id == pid))
                await session.commit()
        finally:
            await engine.dispose()


def test_one_statement_multiple_claims_produces_one_conflict() -> None:
    """Req 2: One client statement contradicting one rule yields 1 conflict even with 2 claims."""
    nli = get_nli_model()
    assert nli.is_available

    m1 = normalize_message(
        "Do not store patient medical records online.",
        turn_number=1,
        sender="client",
    )
    v_excl = verify_claim(
        ClaimInput(
            claim_text="Do not store patient medical records online.",
            quote="Do not store patient medical records online",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="content_data_ownership",
            owner="builder",
        ),
        [m1],
        nli=nli,
    )
    assert v_excl.evidence is not None
    existing = [
        {
            "claim_id": "c_excl",
            "claim_text": v_excl.claim_text,
            "full_clause": v_excl.evidence.full_clause,
            "is_exclusion": True,
            "dimension": v_excl.dimension,
            "evidence_id": "ev_excl",
        }
    ]

    m2 = normalize_message(
        "Actually, store patient medical records online for doctors to view.",
        turn_number=2,
        sender="client",
    )
    v_new1 = verify_claim(
        ClaimInput(
            claim_text="Store patient medical records online for doctors to view",
            quote="store patient medical records online for doctors to view",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="content_data_ownership",
            owner="builder",
        ),
        [m2],
        nli=nli,
    )
    v_new2 = verify_claim(
        ClaimInput(
            claim_text="Doctors viewing patient medical records online",
            quote="store patient medical records online for doctors to view",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="users_roles",
            owner="builder",
        ),
        [m2],
        nli=nli,
    )
    contr = find_contradictions(existing_claims=existing, new_results=[v_new1, v_new2], nli=nli)
    assert len(contr) == 1


async def test_build_and_quote_blockers_rank_above_final_signoff() -> None:
    """Req 3: Access, core features, and launch date always rank above acceptance_signoff."""
    candidates = [
        QuestionCandidate(
            key="signoff_q",
            decision_key="signoff",
            dimension="acceptance_signoff",
            pairs=("A-B", "A-C", "B-C"),
            template_text="How should we do final sign-off?",
            template_options=("Quick email", "Formal checklist"),
            impact=5,
            risk=5,
            effort=1,
        ),
        QuestionCandidate(
            key="access_q",
            decision_key="access",
            dimension="authentication_access",
            pairs=("A-B",),
            template_text="How should staff log in?",
            template_options=("Shared password", "Individual logins"),
            impact=2,
            risk=2,
            effort=2,
        ),
        QuestionCandidate(
            key="features_q",
            decision_key="features",
            dimension="features_actions",
            pairs=("A-B",),
            template_text="What should the booking list show?",
            template_options=("Upcoming bookings", "Full history"),
            impact=2,
            risk=2,
            effort=2,
        ),
        QuestionCandidate(
            key="timeline_q",
            decision_key="timeline",
            dimension="timeline",
            pairs=("A-B",),
            template_text="What is your exact launch date?",
            template_options=("Within 2 weeks", "Next month"),
            impact=2,
            risk=2,
            effort=2,
        ),
    ]
    res = await rank_and_word_questions(candidates=candidates)
    keys = [q.key for q in res.questions]
    assert keys.index("access_q") < keys.index("signoff_q")
    assert keys.index("features_q") < keys.index("signoff_q")
    assert keys.index("timeline_q") < keys.index("signoff_q")


def test_date_input_and_client_wording_no_exclusion() -> None:
    """Req 4 & 5: 'soon'/'next week' sets date input_type; conflict options name feature."""
    from app.pipeline.divergence import DivergenceResult

    m1 = normalize_message(
        "No online food ordering for now. We will send photos next week. Please launch soon.",
        turn_number=1,
        sender="client",
    )
    v_date = verify_claim(
        ClaimInput(
            claim_text="Please launch soon.",
            quote="Please launch soon",
            sentence_id="M1.S3",
            occurrence=1,
            proposed_classification="Unclear",
            dimension="timeline",
            owner="builder",
        ),
        [m1],
    )
    div = DivergenceResult(
        decisions=(),
        rejected_scenarios=(),
        mode="live",
        is_verified_live=True,
        model="gemini-3.5-flash-lite",
        calls_used=0,
        tokens=0,
        latency_ms=0.0,
    )
    cands = build_question_candidates(
        verified_claims=[v_date],
        divergence=div,
        active_conflicts=[
            (
                "conflict_1",
                "Conflict: No online food ordering for now vs. Add online food ordering for pickup",
                "features_actions",
            )
        ],
    )
    date_cand = next(c for c in cands if c.dimension == "timeline")
    assert date_cand.input_type == "date"

    conflict_cand = next(c for c in cands if c.has_active_conflict)
    joined_opts = " ".join(conflict_cand.template_options).lower()
    assert "exclusion" not in joined_opts
    assert "newly requested feature" not in joined_opts
    assert "online food ordering" in joined_opts or "pickup" in joined_opts


async def test_answered_conflict_stops_asking_and_keep_original_restores_and_approve_saves_version(
    api_client: tuple[httpx.AsyncClient, list[tuple[str, int]], list[uuid.UUID]],
) -> None:
    """Req 1, 6, 7: Answered conflict stops asking; keep-original restores; Approve saves."""
    client, responses, created_ids = api_client
    hdr_and_id: list[tuple[str, dict[str, str]]] = []

    # Project A: Answered conflict -> stops asking conflict question -> Approve saves v1
    p1 = (await client.post("/projects", json={"title": "Spice Garden"})).json()
    pid1, hdr1 = p1["id"], {"X-Project-Token": p1["access_token"]}
    created_ids.append(uuid.UUID(pid1))
    hdr_and_id.append((pid1, hdr1))

    m1_text = "No online food ordering for now. Please launch soon."
    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "No online food ordering for now.",
                                "quote": "No online food ordering for now",
                                "sentence_id": "M1.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            },
                            {
                                "claim_text": "Please launch soon.",
                                "quote": "Please launch soon",
                                "sentence_id": "M1.S2",
                                "occurrence": 1,
                                "proposed_classification": "Unclear",
                                "dimension": "timeline",
                                "owner": "builder",
                            },
                        ]
                    }
                ),
                40,
            ),
            (json.dumps({"decisions": []}), 20),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "clarify_timeline",
                                "text": "What exact launch date works for Spice Garden?",
                                "bounded_options": ["Within 2 weeks", "Next month"],
                            }
                        ]
                    }
                ),
                20,
            ),
        ]
    )
    assert (
        await client.post(
            f"/projects/{pid1}/analyze",
            headers=hdr1,
            json={"raw_text": m1_text, "sender": "client"},
        )
    ).status_code == 200

    # M2 conflict
    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "customers to order food online for pickup",
                                "quote": "customers to order food online for pickup",
                                "sentence_id": "M2.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            }
                        ]
                    }
                ),
                30,
            ),
            (json.dumps({"conflicts": []}), 15),
            (json.dumps({"decisions": []}), 20),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "conflict_1",
                                "text": "Should we add online pickup ordering or keep it off?",
                                "bounded_options": [
                                    "Add online pickup ordering",
                                    "Keep online food ordering off",
                                ],
                            }
                        ]
                    }
                ),
                20,
            ),
        ]
    )
    r2 = await client.post(
        f"/projects/{pid1}/reply",
        headers=hdr1,
        json={
            "raw_text": "Actually, we do want customers to order food online for pickup.",
            "sender": "client",
            "question_answers": [],
        },
    )
    assert r2.status_code == 200
    assert len(r2.json()["conflicts"]) == 1

    # M3 answered conflict: "yes, add pickup ordering" -> stops asking conflict question!
    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "add online pickup ordering",
                                "quote": "add pickup ordering",
                                "sentence_id": "M3.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            }
                        ]
                    }
                ),
                25,
            ),
            (json.dumps({"conflicts": []}), 15),
            (
                json.dumps(
                    {
                        "areas": [
                            {"area": "Frontend", "impact": "Add pickup ordering UI"},
                            {"area": "Backend", "impact": "Add pickup endpoint"},
                            {"area": "Database", "impact": "Store pickup orders"},
                            {"area": "Permissions/Security", "impact": "Staff view orders"},
                            {"area": "External Dependencies", "impact": "None"},
                            {"area": "Testing", "impact": "Test pickup checkout"},
                            {"area": "Delivery Commitments", "impact": "Confirm launch date"},
                            {
                                "area": "Existing Project Scope",
                                "impact": "Update food ordering rule",
                            },
                        ]
                    }
                ),
                40,
            ),
            (json.dumps({"decisions": []}), 15),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "clarify_timeline",
                                "text": "What exact launch date works for Spice Garden?",
                                "bounded_options": ["Within 2 weeks", "Next month"],
                            }
                        ]
                    }
                ),
                15,
            ),
        ]
    )
    r3 = await client.post(
        f"/projects/{pid1}/reply",
        headers=hdr1,
        json={"raw_text": "yes, add pickup ordering", "sender": "client", "question_answers": []},
    )
    assert r3.status_code == 200
    w3 = r3.json()
    assert len(w3["proposed_changes"]) == 1
    assert w3["versions"] == []  # Req 7: Not saved until Approve clicked
    assert not any("pickup" in q["text"].lower() for q in w3["questions"])  # Req 1: Stopped asking

    # Req 7: Approve saves v1
    app_res = await client.post(
        f"/projects/{pid1}/approve",
        headers=hdr1,
        json={"approved_by": "owner@spice.com", "resolve_proposed_changes": True},
    )
    assert app_res.status_code == 200
    assert app_res.json()["number"] == 1

    # Project B: "No, keep it as before" clears conflict and restores original rule (Req 6)
    responses.clear()
    p2 = (await client.post("/projects", json={"title": "Keep Original"})).json()
    pid2, hdr2 = p2["id"], {"X-Project-Token": p2["access_token"]}
    created_ids.append(uuid.UUID(pid2))

    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "No online food ordering for now.",
                                "quote": "No online food ordering for now",
                                "sentence_id": "M1.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            }
                        ]
                    }
                ),
                30,
            ),
        ]
    )
    assert (
        await client.post(
            f"/projects/{pid2}/analyze",
            headers=hdr2,
            json={"raw_text": "No online food ordering for now.", "sender": "client"},
        )
    ).status_code == 200

    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "customers to order food online for pickup",
                                "quote": "customers to order food online for pickup",
                                "sentence_id": "M2.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            }
                        ]
                    }
                ),
                25,
            ),
            (json.dumps({"conflicts": []}), 15),
            (json.dumps({"decisions": []}), 15),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "conflict_1",
                                "text": "Keep online food ordering off or add pickup?",
                                "bounded_options": [
                                    "Add online pickup ordering",
                                    "Keep online food ordering off",
                                ],
                            }
                        ]
                    }
                ),
                20,
            ),
        ]
    )
    assert (
        await client.post(
            f"/projects/{pid2}/reply",
            headers=hdr2,
            json={
                "raw_text": "Actually, we do want customers to order food online for pickup.",
                "sender": "client",
                "question_answers": [],
            },
        )
    ).status_code == 200

    # M3: "No, keep it as before"
    responses.extend(
        [
            (json.dumps({"candidates": []}), 15),
            (json.dumps({"decisions": []}), 15),
        ]
    )
    r_keep = await client.post(
        f"/projects/{pid2}/reply",
        headers=hdr2,
        json={"raw_text": "No, keep it as before", "sender": "client", "question_answers": []},
    )
    assert r_keep.status_code == 200
    w_keep = r_keep.json()
    assert [c for c in w_keep["conflicts"] if c["status"] == "open"] == []
    assert len(w_keep["brief_summary"]["exclusions"]) == 1
    assert "No online food ordering" in w_keep["brief_summary"]["exclusions"][0]["claim_text"]
