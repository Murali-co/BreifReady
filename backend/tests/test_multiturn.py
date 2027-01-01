"""Phase 8 integration tests: M1->M2->v1->M3 conflict->M4 8-area impact->v2 & diff."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest_asyncio
from sqlalchemy import text

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.session import create_engine, create_session_factory
from app.llm.client import LLMClient, ReplayStore
from app.main import create_app
from app.pipeline.multiturn import IMPACT_AREAS

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)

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


@pytest_asyncio.fixture
async def mt_client() -> AsyncGenerator[tuple[httpx.AsyncClient, list[uuid.UUID]], None]:
    """Provide an AsyncClient wired to real Postgres + turn-aware replay store."""
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"

    def override_llm() -> LLMClient:
        return LLMClient(
            settings=Settings(llm_mode="replay"),
            replay_store=_TurnAwareReplayStore(replay_dir),
        )

    app.dependency_overrides[get_llm_client] = override_llm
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


async def test_golden_multiturn_m1_m2_v1_m3_conflict_m4_v2_and_diff(
    mt_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """Verify full M1 -> M2 -> v1 -> M3 conflict -> M4 8-area impact -> v2 -> diff/1/2."""
    client, created_ids = mt_client
    created = (await client.post("/projects", json={"title": "Multi-Turn Storefront"})).json()
    pid = created["id"]
    token = created["access_token"]
    created_ids.append(uuid.UUID(pid))
    headers = {"X-Project-Token": token}

    # --- Turn 1: M1 ---
    ws1 = (
        await client.post(
            f"/projects/{pid}/analyze",
            json={"raw_text": GOLDEN_M1, "sender": "client"},
            headers=headers,
        )
    ).json()
    initial_q_count = len(ws1["questions"])
    assert 1 <= initial_q_count <= 5

    # Explicitly answer one question with "Not sure" (must stay open) and one concrete answer
    admin_auth_q = next(
        (q for q in ws1["questions"] if "sign in" in q["text"].lower()),
        None,
    )
    signoff_q = next(
        (q for q in ws1["questions"] if "sign-off" in q["text"].lower()),
        None,
    )
    explicit_answers = []
    if admin_auth_q:
        explicit_answers.append({"question_id": admin_auth_q["id"], "answer": "Single admin email"})
    if signoff_q:
        explicit_answers.append({"question_id": signoff_q["id"], "answer": "Not sure"})

    # --- Turn 2: M2 (resolves dashboard, refunds exclusion, Stripe Checkout, 8 May 2027) ---
    ws2 = (
        await client.post(
            f"/projects/{pid}/reply",
            json={
                "raw_text": GOLDEN_M2,
                "sender": "client",
                "question_answers": explicit_answers,
            },
            headers=headers,
        )
    ).json()

    assert len(ws2["messages"]) == 2
    assert ws2["conflicts"] == []
    # Answered questions dropped; "Not sure" remains open
    assert len(ws2["questions"]) < initial_q_count
    if signoff_q:
        assert any(
            q["id"] == signoff_q["id"]
            or q.get("ratings", {}).get("dimension") == "acceptance_signoff"
            for q in ws2["questions"]
        )
    if admin_auth_q:
        assert all(q["id"] != admin_auth_q["id"] for q in ws2["questions"])

    # Date 8 May 2027 is flagged for review
    assert any(flag["date"] == "8 May 2027" for flag in ws2["date_review_flags"])

    # M1 -> M2 yields approvable baseline v1 with read-only dashboard, Stripe Checkout, 8 May 2027
    v1_resp = await client.post(
        f"/projects/{pid}/approve",
        json={"approved_by": "freelancer@example.com"},
        headers=headers,
    )
    assert v1_resp.status_code == 200, v1_resp.text
    v1 = v1_resp.json()
    assert v1["number"] == 1
    v1_texts = " | ".join(c["claim_text"] for c in v1["snapshot"]["confirmed_brief"])
    assert "View only for paid orders" in v1_texts
    assert "Use Stripe Checkout" in v1_texts
    assert "8 May 2027" in v1_texts

    # --- Turn 3: M3 (contradicts M2 "No refunds in the dashboard.") ---
    ws3 = (
        await client.post(
            f"/projects/{pid}/reply",
            json={"raw_text": GOLDEN_M3, "sender": "client"},
            headers=headers,
        )
    ).json()

    assert len(ws3["conflicts"]) == 1
    conflict = ws3["conflicts"][0]
    assert conflict["status"] == "open"
    assert ws3["hold_estimate"] is True
    assert ws3["blockers_count"] >= 1

    # Conflict claim has Unclear • Conflict Flagged and BOTH quotes/offsets linked
    conflict_claim = next(c for c in ws3["claims"] if c["subtype"] == "Unclear • Conflict Flagged")
    assert conflict_claim["classification"] == "Unclear"
    assert ws3["questions"][0]["rank"] == 1

    # Verify both evidence rows exist in Postgres (M2 [27:55] and M3 [16:67])
    engine = create_engine(TEST_DATABASE_URL)
    factory = create_session_factory(engine)
    async with factory() as session:
        ev_rows = (
            await session.execute(
                text(
                    'SELECT e.id, e.start, e."end", m.turn_number '
                    "FROM evidence e JOIN messages m ON e.message_id = m.id "
                    "WHERE e.id IN (:a, :b)"
                ),
                {
                    "a": uuid.UUID(conflict["evidence_a_id"]),
                    "b": uuid.UUID(conflict["evidence_b_id"]),
                },
            )
        ).all()
        by_turn = {row[3]: (row[1], row[2]) for row in ev_rows}
        assert by_turn[2] == (27, 55)
        assert by_turn[3] == (16, 67)
    await engine.dispose()

    # M3 blocks approval with 409
    blocked_approve = await client.post(
        f"/projects/{pid}/approve",
        json={"approved_by": "freelancer@example.com"},
        headers=headers,
    )
    assert blocked_approve.status_code == 409

    # --- Turn 4: M4 (explicit resolution -> 8-area preview, old rule unretired until approval) ---
    ws4 = (
        await client.post(
            f"/projects/{pid}/reply",
            json={"raw_text": GOLDEN_M4, "sender": "client"},
            headers=headers,
        )
    ).json()

    assert len(ws4["proposed_changes"]) == 1
    proposal = ws4["proposed_changes"][0]
    assert proposal["status"] == "Proposed"
    areas = [a["area"] for a in proposal["impact_preview"]]
    assert areas == list(IMPACT_AREAS)

    # Old rule ("No refunds in the dashboard") is STILL present until human approval!
    active_texts_before_approval = [c["claim_text"] for c in ws4["claims"]]
    assert any("No refunds" in t for t in active_texts_before_approval)

    # Human approval retires old rule, resolves conflict, and creates immutable v2
    v2_resp = await client.post(
        f"/projects/{pid}/approve",
        json={"approved_by": "freelancer@example.com", "resolve_proposed_changes": True},
        headers=headers,
    )
    assert v2_resp.status_code == 200, v2_resp.text
    v2 = v2_resp.json()
    assert v2["number"] == 2
    v2_texts = " | ".join(c["claim_text"] for c in v2["snapshot"]["confirmed_brief"])
    assert "Managers can issue full refunds" in v2_texts
    assert "Everyone else can only view" in v2_texts
    assert "No refunds" not in v2_texts

    # --- Diff v1 vs v2 ---
    diff_resp = await client.get(f"/projects/{pid}/diff/1/2", headers=headers)
    assert diff_resp.status_code == 200, diff_resp.text
    diff = diff_resp.json()
    assert diff["from_version"] == 1
    assert diff["to_version"] == 2
    added_texts = [c["claim_text"] for c in diff["added_claims"]]
    removed_texts = [c["claim_text"] for c in diff["removed_claims"]]
    assert "Managers can issue full refunds" in added_texts
    assert "Everyone else can only view" in added_texts
    assert any("No refunds" in t for t in removed_texts)

    # Confirm v1 baseline was never overwritten
    ws_final = (await client.get(f"/projects/{pid}", headers=headers)).json()
    assert [v["number"] for v in ws_final["versions"]] == [2, 1]
    assert "No refunds" in str(ws_final["versions"][1]["snapshot"])
