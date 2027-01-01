"""Failing-first tests for Typos conflict tolerance, uncertain conflict check approval block,
underspecified vague prompt handling, and reduced LLM call count without skipping checks."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.session import create_engine, create_session_factory
from app.llm.client import LLMClient, ReplayStore
from app.main import create_app
from app.pipeline.extractor import ExtractedCandidate, ExtractionOutput
from app.pipeline.multiturn import find_contradictions
from app.pipeline.nli import NLIModelProtocol, NLIPrediction, get_nli_model
from app.pipeline.normalizer import normalize_message
from app.pipeline.orchestrator import run_analysis_pipeline
from app.pipeline.verifier import ClaimInput, verify_claim


class _UnavailableNLI(NLIModelProtocol):
    @property
    def is_available(self) -> bool:
        return False

    def predict(self, premise: str, hypothesis: str) -> NLIPrediction:
        raise RuntimeError("NLI unavailable")


def test_typo_contradiction_detected_between_odering_and_order() -> None:
    """Typo 'no online odering' must conflict with 'add order button so they can order and pay'."""
    nli = get_nli_model()
    assert nli.is_available, "Real ONNX NLI model must be available"

    m1 = normalize_message(
        "ppl shud order on whatsapp only. no online odering.", 1, sender="client"
    )
    m2 = normalize_message(
        "ok add order button so they can order and pay on the site", 2, sender="client"
    )

    # Simulate M1 having extracted specifically the typo clause "no online odering"
    v1 = verify_claim(
        ClaimInput(
            claim_text="no online odering",
            quote="no online odering",
            sentence_id="M1.S2",
            occurrence=1,
            proposed_classification="Confirmed",
            proposed_subtype="Confirmed • Exclusion",
            dimension="features_actions",
            owner="client",
        ),
        [m1],
        nli=nli,
    )
    assert v1.status == "verified"
    assert v1.subtype == "Confirmed • Exclusion"

    v2 = verify_claim(
        ClaimInput(
            claim_text="add order button so they can order and pay on the site",
            quote="ok add order button so they can order and pay on the site",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            proposed_subtype=None,
            dimension="features_actions",
            owner="builder",
        ),
        [m1, m2],
        nli=nli,
    )
    assert v2.status == "verified"

    existing_pool = [
        {
            "claim_id": str(uuid.uuid4()),
            "claim_text": v1.claim_text,
            "full_clause": v1.evidence.full_clause if v1.evidence else "no online odering",
            "is_exclusion": True,
            "dimension": v1.dimension,
            "evidence_id": str(uuid.uuid4()),
        }
    ]
    contradictions = find_contradictions(
        existing_claims=existing_pool,
        new_results=[v2],
        nli=nli,
    )
    assert len(contradictions) == 1, f"Expected typo contradiction, got {contradictions}"


def test_vague_generic_app_request_is_never_confirmed() -> None:
    """'I need an app for my business. Make it good.' must never produce a Confirmed feature."""
    nli = get_nli_model()
    assert nli.is_available, "Real ONNX NLI model must be available"

    msg = normalize_message("I need an app for my business. Make it good.", 1, sender="client")
    res1 = verify_claim(
        ClaimInput(
            claim_text="I need an app for my business.",
            quote="I need an app for my business.",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            proposed_subtype=None,
            dimension="goals_product",
            owner="builder",
        ),
        [msg],
        nli=nli,
    )
    assert res1.status == "verified"
    assert res1.classification == "Unclear", (
        f"Expected Unclear for generic request, got {res1.classification} ({res1.reason})"
    )


@pytest.mark.asyncio
async def test_uncertain_or_skipped_conflict_check_blocks_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If either conflict check fails, is skipped, or is uncertain, block approval."""
    db_url = os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready"
    )
    settings = Settings(database_url=db_url, llm_mode="replay")
    app = create_app()
    app.state.settings = settings

    m1_text = "We run a bakery. No online ordering."
    m2_text = "Please add an order button on the website."

    replay_entries: dict[str, Any] = {
        "extraction": ExtractionOutput(
            candidates=[
                ExtractedCandidate(
                    claim_text="No online ordering",
                    quote="No online ordering.",
                    sentence_id="M1.S2",
                    occurrence=1,
                    proposed_classification="Confirmed",
                    dimension="features_actions",
                    owner="client",
                )
            ]
        ).model_dump(),
        "divergence": {
            "decisions": [
                {
                    "decision_key": "bakery_setup",
                    "dimension": "goals_product",
                    "impact": 3,
                    "risk": 2,
                    "effort": 2.0,
                    "scenario_pairs": ["A-B"],
                    "question_text": "What should the bakery website show?",
                    "question_options": ["Menu only", "Menu and prices"],
                    "interpretations": [
                        {
                            "tier": "Minimal",
                            "summary": "Menu only",
                            "core_features": ["Menu page"],
                            "permissions": [],
                            "external_dependencies": [],
                            "architecture_and_db": [],
                            "testing": [],
                            "complexity": "low",
                            "risk": "Low",
                        },
                        {
                            "tier": "Intermediate",
                            "summary": "Menu and prices",
                            "core_features": ["Menu page", "Prices"],
                            "permissions": [],
                            "external_dependencies": [],
                            "architecture_and_db": [],
                            "testing": [],
                            "complexity": "medium",
                            "risk": "Medium",
                        },
                    ],
                }
            ]
        },
        "question_wording": {
            "questions": [
                {
                    "key": "bakery_setup",
                    "question_text": "What should the bakery website show?",
                    "options": ["Menu only", "Menu and prices"],
                }
            ]
        },
    }

    replay_llm = LLMClient(settings=settings, replay_store=ReplayStore(entries=replay_entries))
    app.state.llm_client = replay_llm
    app.dependency_overrides[get_llm_client] = lambda: replay_llm
    app.state.nli_model = get_nli_model()
    engine = create_engine(db_url)
    app.state.db_engine = engine
    app.state.db_session_factory = create_session_factory(engine)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            c_resp = await client.post("/projects", json={"title": "Uncertain Conflict Gate Test"})
            assert c_resp.status_code == 201
            pid = c_resp.json()["id"]
            token = c_resp.json()["access_token"]
            headers = {"X-Project-Token": token}

            a_resp = await client.post(
                f"/projects/{pid}/analyze",
                headers=headers,
                json={"raw_text": m1_text, "idempotency_key": f"m1-{pid}"},
            )
            assert a_resp.status_code == 200, a_resp.text

            # Force local NLI unavailable during reply so conflict check is skipped/uncertain
            monkeypatch.setattr("app.api.projects.get_nli_model", lambda: _UnavailableNLI())

            # Reply with M2 while NLI is unavailable -> conflict check is skipped/uncertain
            r_resp = await client.post(
                f"/projects/{pid}/reply",
                headers=headers,
                json={"raw_text": m2_text, "sender": "client"},
            )
            assert r_resp.status_code == 200, r_resp.text

            # Approval without explicit uncertain-reply review confirmation must be blocked (409)
            app_resp = await client.post(
                f"/projects/{pid}/approve",
                headers=headers,
                json={
                    "approved_by": "tester",
                    "reviewed_flagged_items": True,
                    "confirmed_latest_reply": True,
                },
            )
            assert app_resp.status_code == 409, (
                f"Expected 409 for uncertain conflict check, got {app_resp.status_code}"
            )
            assert app_resp.json()["error"]["code"] == "conflict_check_uncertain"

            # Explicit review of the uncertain reply unlocks approval
            app_resp2 = await client.post(
                f"/projects/{pid}/approve",
                headers=headers,
                json={
                    "approved_by": "tester",
                    "reviewed_flagged_items": True,
                    "confirmed_latest_reply": True,
                    "reviewed_uncertain_reply": True,
                },
            )
            assert app_resp2.status_code == 200, app_resp2.text

            await client.delete(f"/projects/{pid}", headers=headers)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_pipeline_uses_two_llm_calls_when_divergence_provides_question_wording() -> None:
    """When divergence provides live question wording, M1 takes 2 LLM calls."""
    settings = Settings(llm_mode="replay")
    replay_entries: dict[str, Any] = {
        "extraction": ExtractionOutput(
            candidates=[
                ExtractedCandidate(
                    claim_text="Online store",
                    quote="online store",
                    sentence_id="M1.S1",
                    occurrence=1,
                    proposed_classification="Confirmed",
                    dimension="goals_product",
                    owner="builder",
                ),
                ExtractedCandidate(
                    claim_text="Modern style",
                    quote="modern",
                    sentence_id="M1.S1",
                    occurrence=1,
                    proposed_classification="Unclear",
                    dimension="goals_product",
                    owner="builder",
                ),
            ]
        ).model_dump(),
        "divergence": {
            "decisions": [
                {
                    "decision_key": "store_style",
                    "dimension": "goals_product",
                    "impact": 4,
                    "risk": 3,
                    "effort": 2.0,
                    "scenario_pairs": ["A-B", "A-C"],
                    "question_text": "What visual style do you prefer for your online store?",
                    "question_options": ["Minimal layout", "Brand-focused layout", "Custom theme"],
                    "interpretations": [
                        {
                            "tier": "Minimal",
                            "summary": "Minimal layout",
                            "core_features": ["Clean catalog"],
                            "permissions": [],
                            "external_dependencies": [],
                            "architecture_and_db": [],
                            "testing": [],
                            "complexity": "low",
                            "risk": "Low",
                        },
                        {
                            "tier": "Intermediate",
                            "summary": "Brand-focused layout",
                            "core_features": ["Custom colors"],
                            "permissions": [],
                            "external_dependencies": [],
                            "architecture_and_db": [],
                            "testing": [],
                            "complexity": "medium",
                            "risk": "Medium",
                        },
                    ],
                }
            ]
        },
        # Deliberately omit question_wording fixture: if pipeline tries a 3rd call, it will fail!
    }
    llm_client = LLMClient(settings=settings, replay_store=ReplayStore(entries=replay_entries))
    nli = get_nli_model()
    msg = normalize_message("We need a modern online store.", 1, sender="client")

    out = await run_analysis_pipeline(messages=[msg], llm_client=llm_client, nli=nli)
    assert out.llm_calls == 2, f"Expected 2 LLM calls, got {out.llm_calls}"
    assert len(out.ranking.questions) >= 1
    assert "What visual style do you prefer" in out.ranking.questions[0].text
