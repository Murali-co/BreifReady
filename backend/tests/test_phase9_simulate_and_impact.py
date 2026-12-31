"""Phase 9 tests: 8-area Proposed preview, selective retirement, and DB-unchanged simulate."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy import text

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.session import create_engine, create_session_factory
from app.llm.client import LLMClient, ReplayStore
from app.main import create_app
from app.pipeline.multiturn import IMPACT_AREAS

GOLDEN_M1 = (
    "We need a modern online store with a simple admin dashboard and hosted checkout, "
    "built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP."
)
GOLDEN_M2 = (
    "View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. "
    "Launch by 8 May 2027."
)
GOLDEN_M3 = "Actually, let’s let managers refund paid orders from the dashboard."
GOLDEN_M4 = (
    "Replace the earlier rule. Managers can issue full refunds. Everyone else can only view."
)


class _TurnAwareReplayStore(ReplayStore):
    """Routes extraction replay fixtures dynamically by the turn tag present in user_content."""

    def __init__(self, replay_dir: Path) -> None:
        super().__init__(replay_dir=replay_dir)

    def get(self, stage: str, user_content: str, replay_key: str | None = None) -> str:
        assert self._replay_dir is not None
        if stage == "extraction":
            if "[M4 " in user_content:
                return (self._replay_dir / "extraction_golden_m4.json").read_text(encoding="utf-8")
            if "[M3 " in user_content:
                return (self._replay_dir / "extraction_golden_m3.json").read_text(encoding="utf-8")
            if "[M2 " in user_content:
                return (self._replay_dir / "extraction_golden_m2.json").read_text(encoding="utf-8")
            return (self._replay_dir / "extraction_golden_m1.json").read_text(encoding="utf-8")
        if stage == "divergence":
            return (self._replay_dir / "divergence_golden_m1.json").read_text(encoding="utf-8")
        if stage == "question_wording":
            return (self._replay_dir / "question_wording_golden_m1.json").read_text(
                encoding="utf-8"
            )
        return super().get(stage, user_content, replay_key=replay_key)

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)

ALL_TABLES: tuple[str, ...] = (
    "projects",
    "messages",
    "analysis_runs",
    "claims",
    "evidence",
    "blocked_suggestions",
    "hypotheses",
    "questions",
    "conflicts",
    "versions",
    "audit_log",
)


class _CountingReplayLLMClient(LLMClient):
    """Tracks every LLM call to prove /simulate makes zero calls."""

    def __init__(self, settings: Settings, replay_store: _TurnAwareReplayStore) -> None:
        super().__init__(settings=settings, replay_store=replay_store)
        self.call_count = 0

    async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
        self.call_count += 1
        return await super().generate_structured(*args, **kwargs)


@pytest_asyncio.fixture
async def phase9_client() -> AsyncGenerator[
    tuple[httpx.AsyncClient, _CountingReplayLLMClient, list[uuid.UUID]], None
]:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"
    counting_llm = _CountingReplayLLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=_TurnAwareReplayStore(replay_dir),
    )
    app.dependency_overrides[get_llm_client] = lambda: counting_llm
    created_ids: list[uuid.UUID] = []

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, counting_llm, created_ids

    if created_ids:
        engine = create_engine(TEST_DATABASE_URL)
        factory = create_session_factory(engine)
        async with factory() as session:
            for pid in created_ids:
                await session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": pid})
            await session.commit()
        await engine.dispose()


async def _snapshot_db_counts() -> dict[str, int]:
    engine = create_engine(TEST_DATABASE_URL)
    factory = create_session_factory(engine)
    counts: dict[str, int] = {}
    async with factory() as session:
        for table in ALL_TABLES:
            res = await session.execute(text(f"SELECT COUNT(*) FROM {table}"))
            counts[table] = int(res.scalar_one())
    await engine.dispose()
    return counts


async def test_8_area_proposed_preview_selective_retirement_and_read_only_simulate(
    phase9_client: tuple[httpx.AsyncClient, _CountingReplayLLMClient, list[uuid.UUID]],
) -> None:
    """Verify Proposed 8-area preview, selective refund retirement on M4, and read-only simulate."""
    client, counting_llm, created_ids = phase9_client
    created = (await client.post("/projects", json={"title": "Phase 9 Simulator"})).json()
    pid = created["id"]
    token = created["access_token"]
    created_ids.append(uuid.UUID(pid))
    headers = {"X-Project-Token": token}

    # Analyze M1
    ws1 = (
        await client.post(
            f"/projects/{pid}/analyze",
            json={"raw_text": GOLDEN_M1, "sender": "client"},
            headers=headers,
        )
    ).json()
    assert len(ws1["hypotheses"]) > 0
    assert len(ws1["questions"]) > 0

    # --- Simulate on M1 BEFORE any DB changes: deterministic, 0 LLM calls, 0 DB writes ---
    calls_before_sim = counting_llm.call_count
    counts_before_sim = await _snapshot_db_counts()

    dash_q = ws1["questions"][0]
    sim_payload = {
        "answers": [
            {"question_id": dash_q["id"], "answer": "Issue refunds and export audit logs"}
        ],
        "decision_tiers": {"checkout_provider": "Minimal"},
    }
    sim1 = await client.post(f"/projects/{pid}/simulate", json=sim_payload, headers=headers)
    sim2 = await client.post(f"/projects/{pid}/simulate", json=sim_payload, headers=headers)

    assert sim1.status_code == 200, sim1.text
    assert sim2.status_code == 200, sim2.text
    assert sim1.json() == sim2.json()  # Deterministic
    assert sim1.json()["is_simulation"] is True
    assert sim1.json()["highest_complexity"] == "high"
    assert any("refund" in f.lower() for f in sim1.json()["added_features"])
    assert any("rbac" in p.lower() for p in sim1.json()["added_permissions"])
    assert counting_llm.call_count == calls_before_sim  # Zero LLM calls
    assert await _snapshot_db_counts() == counts_before_sim  # DB completely unchanged

    # --- Progress M2 -> v1 -> M3 -> M4 ---
    await client.post(
        f"/projects/{pid}/reply",
        json={"raw_text": GOLDEN_M2, "sender": "client"},
        headers=headers,
    )
    v1_resp = await client.post(
        f"/projects/{pid}/approve",
        json={"approved_by": "freelancer@example.com"},
        headers=headers,
    )
    assert v1_resp.status_code == 200

    await client.post(
        f"/projects/{pid}/reply",
        json={"raw_text": GOLDEN_M3, "sender": "client"},
        headers=headers,
    )
    ws4 = (
        await client.post(
            f"/projects/{pid}/reply",
            json={"raw_text": GOLDEN_M4, "sender": "client"},
            headers=headers,
        )
    ).json()

    # Before approval of M4: 8-area preview labelled "Proposed", all 8 areas filled
    assert len(ws4["proposed_changes"]) == 1
    proposal = ws4["proposed_changes"][0]
    assert proposal["status"] == "Proposed"
    area_map = {a["area"]: a["impact"] for a in proposal["impact_preview"]}
    assert list(area_map.keys()) == list(IMPACT_AREAS)
    assert all(impact.strip() for impact in area_map.values())
    assert "refund" in (area_map["Frontend"] + area_map["Permissions/Security"]).lower()

    # Approve M4 -> creates v2 and retires ONLY the refund exclusion
    v2_resp = await client.post(
        f"/projects/{pid}/approve",
        json={"approved_by": "freelancer@example.com", "resolve_proposed_changes": True},
        headers=headers,
    )
    assert v2_resp.status_code == 200, v2_resp.text
    v2 = v2_resp.json()
    assert v2["number"] == 2

    v2_texts = [c["claim_text"] for c in v2["snapshot"]["confirmed_brief"]]
    assert not any("No refunds" in t for t in v2_texts)
    assert "No customer accounts" in v2_texts
    assert "Use Stripe Checkout" in v2_texts
    assert "Launch by 8 May 2027" in v2_texts
    assert "Managers can issue full refunds" in v2_texts
    assert "Everyone else can only view" in v2_texts
