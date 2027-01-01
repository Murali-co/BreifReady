"""Regression tests for Problem 1 (isolation), Problem 2 (budget), Problem 3 (live/no demo)."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from google.genai import errors as genai_errors
from sqlalchemy import text

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.session import create_engine, create_session_factory
from app.llm.client import CallBudget, LLMClient, LLMClientError, ReplayStore
from app.main import create_app
from app.pipeline.extractor import extract_candidates
from app.pipeline.multiturn import generate_eight_area_impact_preview
from app.pipeline.normalizer import normalize_thread
from app.pipeline.orchestrator import run_analysis_pipeline

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)


class _ScriptedInvoker:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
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
        self.calls.append(
            {
                "model": model,
                "system_instruction": system_instruction,
                "user_content": user_content,
                "response_schema": response_schema,
            }
        )
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        text, tokens = outcome
        return str(text), int(tokens)


@pytest_asyncio.fixture
async def iso_client() -> AsyncGenerator[tuple[httpx.AsyncClient, list[uuid.UUID]], None]:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"

    class _HashFirstReplayStore(ReplayStore):
        def get(self, stage: str, user_content: str, replay_key: str | None = None) -> str:
            if stage == "extraction" and "veterinary clinic" in user_content:
                return (
                    '{"candidates": [{"claim_text": "Veterinary clinic website", '
                    '"quote": "veterinary clinic website", "sentence_id": "M1.S1", '
                    '"occurrence": 1, "proposed_classification": "Confirmed", '
                    '"dimension": "goals_product", "owner": "builder"}]}'
                )
            if stage == "divergence":
                return (replay_dir / "divergence_golden_m1.json").read_text(encoding="utf-8")
            if stage == "question_wording":
                return (replay_dir / "question_wording_golden_m1.json").read_text(
                    encoding="utf-8"
                )
            return super().get(stage, user_content, replay_key=replay_key)

    app.dependency_overrides[get_llm_client] = lambda: LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=_HashFirstReplayStore(replay_dir),
    )
    created_ids: list[uuid.UUID] = []
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, created_ids

    if created_ids:
        engine = create_engine(TEST_DATABASE_URL)
        factory = create_session_factory(engine)
        async with factory() as session:
            for pid in created_ids:
                await session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": pid})
            await session.commit()
        await engine.dispose()


async def test_analyze_returns_409_when_project_already_has_message(
    iso_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """PROBLEM 1: Sending a new initial message to /analyze on a populated project returns 409."""
    client, created_ids = iso_client
    p = (await client.post("/projects", json={"title": "Client A"})).json()
    created_ids.append(uuid.UUID(p["id"]))
    headers = {"X-Project-Token": p["access_token"]}

    m1 = (
        "We need a modern online store with a simple admin dashboard and hosted checkout, "
        "built quickly. Show paid orders. No customer accounts. We’ll send product photos. "
        "Launch ASAP."
    )
    r1 = await client.post(f"/projects/{p['id']}/analyze", headers=headers, json={"raw_text": m1})
    assert r1.status_code == 200

    r2 = await client.post(
        f"/projects/{p['id']}/analyze",
        headers=headers,
        json={"raw_text": "Second unrelated client clinic website."},
    )
    assert r2.status_code == 409


async def test_two_unrelated_clients_never_cross_over(
    iso_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """PROBLEM 1: Two separate projects remain completely isolated across all entities."""
    client, created_ids = iso_client
    p1 = (await client.post("/projects", json={"title": "Store Client"})).json()
    p2 = (await client.post("/projects", json={"title": "Clinic Client"})).json()
    created_ids.extend([uuid.UUID(p1["id"]), uuid.UUID(p2["id"])])

    m1_store = (
        "We need a modern online store with a simple admin dashboard and hosted checkout, "
        "built quickly. Show paid orders. No customer accounts. We’ll send product photos. "
        "Launch ASAP."
    )
    m1_clinic = "Build a veterinary clinic website with appointment booking."
    r1 = await client.post(
        f"/projects/{p1['id']}/analyze",
        headers={"X-Project-Token": p1["access_token"]},
        json={"raw_text": m1_store},
    )
    assert r1.status_code == 200
    r2 = await client.post(
        f"/projects/{p2['id']}/analyze",
        headers={"X-Project-Token": p2["access_token"]},
        json={"raw_text": m1_clinic},
    )
    assert r2.status_code == 200

    ws1 = (
        await client.get(f"/projects/{p1['id']}", headers={"X-Project-Token": p1["access_token"]})
    ).json()
    ws2 = (
        await client.get(f"/projects/{p2['id']}", headers={"X-Project-Token": p2["access_token"]})
    ).json()

    assert len(ws1["messages"]) == 1
    assert len(ws2["messages"]) == 1
    assert "veterinary clinic" not in str(ws1["messages"])
    assert "veterinary clinic" not in str(ws1["claims"])
    assert "customer accounts" not in str(ws2["messages"])
    assert "customer accounts" not in str(ws2["claims"])


async def test_llm_client_max_2_attempts_per_stage_429_delay_and_real_cause() -> None:
    """PROBLEM 2: Max 2 attempts/stage, >30s 429 aborts cleanly, and primary cause is preserved."""
    settings = Settings(
        llm_mode="live",
        gemini_api_key="test-key",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_model="gemini-3.1-flash-lite",
    )

    # 1. Stage stops at 2 attempts (does NOT burn all 4/4 calls) and keeps first error cause
    invoker_two = _ScriptedInvoker(
        [
            genai_errors.APIError(503, {"error": {"message": "service overloaded"}}),
            genai_errors.APIError(404, {"error": {"message": "fallback model not found"}}),
        ]
    )
    client_two = LLMClient(settings=settings, invoker=invoker_two, backoff_base_seconds=0.0)
    budget = CallBudget()
    with pytest.raises(LLMClientError) as exc_info:
        await client_two.generate_structured(
            stage="extraction",
            system_instruction="sys",
            user_content="msg",
            response_schema=type("Dummy", (), {"model_validate_json": classmethod(lambda c, x: x)}),
            budget=budget,
        )
    assert len(invoker_two.calls) <= 2
    assert budget.calls_used <= 2
    assert "503" in str(exc_info.value) or "overloaded" in str(exc_info.value).lower()

    # 2. 429 with retryDelay > 30s stops immediately and surfaces rate limit wait to user
    invoker_429 = _ScriptedInvoker(
        [
            genai_errors.APIError(
                429,
                {
                    "error": {
                        "message": "Quota exceeded. Please retry in 45s.",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "45s",
                            }
                        ],
                    }
                },
            )
        ]
    )
    sleeps: list[float] = []

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    client_429 = LLMClient(
        settings=settings,
        invoker=invoker_429,
        backoff_base_seconds=0.5,
        sleep_fn=fake_sleep,
    )
    with pytest.raises(LLMClientError) as exc_429:
        await client_429.generate_structured(
            stage="extraction",
            system_instruction="sys",
            user_content="msg",
            response_schema=type("Dummy", (), {"model_validate_json": classmethod(lambda c, x: x)}),
            budget=CallBudget(),
        )
    assert len(invoker_429.calls) == 1
    assert sleeps == []
    assert "45" in str(exc_429.value)


async def test_extractor_drops_only_invalid_candidates_not_whole_response() -> None:
    """PROBLEM 2: One malformed candidate does not fail the entire extraction response."""
    messages = normalize_thread([("client", "Build a clinic website with booking.")])
    partial_bad = (
        '{"candidates": ['
        '{"claim_text": "Clinic website with booking", "quote": "clinic website with booking", '
        '"sentence_id": "M1.S1", "occurrence": 1, "proposed_classification": "Confirmed", '
        '"dimension": "goals_product", "owner": "builder"},'
        '{"claim_text": "Broken non-missing without quote", "quote": "", '
        '"sentence_id": "M1.S1", "occurrence": 1, "proposed_classification": "Confirmed", '
        '"dimension": "goals_product", "owner": "builder"}'
        "]}"
    )
    invoker = _ScriptedInvoker([(partial_bad, 120)])
    client = LLMClient(
        settings=Settings(llm_mode="live", gemini_api_key="test-key"),
        invoker=invoker,
        backoff_base_seconds=0.0,
    )
    res = await extract_candidates(messages=messages, llm_client=client, budget=CallBudget())
    assert len(invoker.calls) == 1
    assert len(res.items) == 1
    assert res.items[0].candidate.claim_text == "Clinic website with booking"


async def test_replay_store_refuses_unrelated_message_on_disk() -> None:
    """PROBLEM 3: Disk ReplayStore must never return a different message's extraction."""
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"
    store = ReplayStore(replay_dir=replay_dir)
    with pytest.raises(LLMClientError):
        store.get("extraction", "Build a veterinary clinic website with pet records.")


async def test_impact_preview_uses_gemini_structured_json_in_live_mode() -> None:
    """PROBLEM 3: Change impact preview calls Gemini in live mode with no hardcoded refund text."""
    impact_json = (
        '{"areas": ['
        '{"area": "Frontend", "impact": "Add appointment slot picker UI."},'
        '{"area": "Backend", "impact": "Expose POST /appointments validation endpoint."},'
        '{"area": "Database", "impact": "Create appointments table with doctor_id FK."},'
        '{"area": "Permissions/Security", "impact": "Restrict slot cancellation to clinic staff."},'
        '{"area": "External Dependencies", "impact": "Verify SMS reminder provider webhook."},'
        '{"area": "Testing", "impact": "Add booking conflict and slot boundary tests."},'
        '{"area": "Delivery Commitments", '
        '"impact": "Confirm launch timeline with clinic owner."},'
        '{"area": "Existing Project Scope", '
        '"impact": "Retire phone-only booking exclusion on approval."}'
        "]}"
    )
    invoker = _ScriptedInvoker([(impact_json, 210)])
    client = LLMClient(
        settings=Settings(llm_mode="live", gemini_api_key="test-key"),
        invoker=invoker,
        backoff_base_seconds=0.0,
    )
    areas, source = await generate_eight_area_impact_preview(
        old_rule_text="Phone-only booking",
        new_rule_text="Online appointment slot booking",
        verified_facts=["Doctor profiles page"],
        flagged_dates=[],
        llm_client=client,
        budget=CallBudget(),
    )
    assert source == "live"
    assert len(areas) == 8
    assert "SMS reminder" in str(areas)
    assert "refund" not in str(areas).lower()


async def test_orchestrator_is_verified_live_false_when_wording_uses_template() -> None:
    """PROBLEM 3: is_verified_live must be False if any AI stage falls back to template."""
    extraction_json = (
        '{"candidates": ['
        '{"claim_text": "Build a modern clinic site", "quote": "modern", '
        '"sentence_id": "M1.S1", "occurrence": 1, "proposed_classification": "Unclear", '
        '"dimension": "design_style", "owner": "builder"}'
        "]}"
    )
    divergence_json = (
        '{"decisions": [{'
        '"decision_key": "design_style", "dimension": "design_style", "interpretations": ['
        '{"tier": "Minimal", "summary": "Clean layout", "core_features": ["Static styles"], '
        '"permissions": [], "external_dependencies": [], "architecture_and_db": [], '
        '"testing": ["Visual check"], "complexity": "low", "risk": "Low risk"},'
        '{"tier": "Intermediate", "summary": "Custom theme", "core_features": ["Theme tokens"], '
        '"permissions": [], "external_dependencies": [], "architecture_and_db": [], '
        '"testing": ["Responsive check"], "complexity": "medium", "risk": "Medium risk"},'
        '{"tier": "Comprehensive", "summary": "Full design system", '
        '"core_features": ["Animations"], '
        '"permissions": [], "external_dependencies": [], "architecture_and_db": [], '
        '"testing": ["Cross-browser"], "complexity": "high", "risk": "Higher effort"}'
        "]}]}"
    )
    invoker = _ScriptedInvoker(
        [
            (extraction_json, 100),
            (divergence_json, 200),
            genai_errors.APIError(400, {"error": {"message": "wording failed"}}),
        ]
    )
    client = LLMClient(
        settings=Settings(llm_mode="live", gemini_api_key="test-key"),
        invoker=invoker,
        backoff_base_seconds=0.0,
    )
    msgs = normalize_thread([("client", "Build a modern clinic site.")])
    out = await run_analysis_pipeline(messages=msgs, llm_client=client)
    assert out.is_verified_live is False
    assert "question_wording" in out.template_fallbacks
