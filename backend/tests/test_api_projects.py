"""Phase 6 integration tests: FastAPI endpoints, auth, idempotency, gate re-run, error paths."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest_asyncio
from sqlalchemy import select, text

from app.api.projects import get_llm_client
from app.config import Settings
from app.db.models import Claim, Conflict, Evidence
from app.db.session import create_engine, create_session_factory
from app.llm.client import LLMClient, ReplayStore
from app.main import create_app

TEST_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://briefready:briefready@localhost:5433/briefready",
)

GOLDEN_M1 = (
    "We need a modern online store with a simple admin dashboard and hosted checkout, "
    "built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP."
)


class _MultiStageReplayStore(ReplayStore):
    """Maps pipeline stage names directly to the Phase 2/4/5 golden replay JSON fixtures."""

    def __init__(self, replay_dir: Path) -> None:
        super().__init__(replay_dir=replay_dir)
        self._stage_files = {
            "extraction": "extraction_golden_m1.json",
            "divergence": "divergence_golden_m1.json",
            "question_wording": "question_wording_golden_m1.json",
        }

    def get(self, stage: str, user_content: str, replay_key: str | None = None) -> str:
        if replay_key is None and stage in self._stage_files:
            path = self._replay_dir / self._stage_files[stage]  # type: ignore[operator]
            return path.read_text(encoding="utf-8")
        return super().get(stage, user_content, replay_key=replay_key)


@pytest_asyncio.fixture
async def api_client() -> AsyncGenerator[tuple[httpx.AsyncClient, list[uuid.UUID]], None]:
    """Provide an AsyncClient wired to real Postgres + replay LLM + cleanup list."""
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"

    def override_llm() -> LLMClient:
        return LLMClient(
            settings=Settings(llm_mode="replay"),
            replay_store=_MultiStageReplayStore(replay_dir),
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


async def test_full_project_lifecycle_idempotency_patch_approve_and_delete(
    api_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """Exercise create -> analyze (idempotent) -> get -> patch -> approve -> questions -> delete."""
    client, created_ids = api_client

    # 1. Create project
    create_resp = await client.post("/projects", json={"title": "Golden Storefront"})
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    project_id = created["id"]
    token = created["access_token"]
    created_ids.append(uuid.UUID(project_id))
    assert token

    headers = {"X-Project-Token": token}

    # 2. Analyze M1 with Idempotency-Key
    analyze_headers = {**headers, "Idempotency-Key": "run-m1-key-1"}
    analyze_resp = await client.post(
        f"/projects/{project_id}/analyze",
        json={"raw_text": GOLDEN_M1, "sender": "client"},
        headers=analyze_headers,
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    workspace = analyze_resp.json()
    assert len(workspace["messages"]) == 1
    assert workspace["messages"][0]["raw_text"] == GOLDEN_M1
    assert workspace["latest_run"]["mode"] == "replay"
    assert workspace["is_verified_live"] is False
    assert workspace["blockers_count"] > 0
    assert workspace["hold_estimate"] is True
    assert len(workspace["questions"]) <= 5
    assert len(workspace["hypotheses"]) > 0
    assert workspace["brief_summary"]["to_be_confirmed"]

    # Idempotent replay returns exact same run & message count without duplicating
    repeat_resp = await client.post(
        f"/projects/{project_id}/analyze",
        json={"raw_text": GOLDEN_M1, "sender": "client"},
        headers=analyze_headers,
    )
    assert repeat_resp.status_code == 200
    assert len(repeat_resp.json()["messages"]) == 1
    assert repeat_resp.json()["latest_run"]["id"] == workspace["latest_run"]["id"]

    # 3. GET /projects/{id}
    get_resp = await client.get(f"/projects/{project_id}", headers=headers)
    assert get_resp.status_code == 200
    assert "access_token_hash" not in str(get_resp.json()["project"])

    # 4. PATCH /projects/{id}/claims/{claim_id} re-runs Verification Gate
    store_claim = next(
        c for c in workspace["claims"] if "online store" in c["claim_text"].lower()
    )
    # 4a. Valid verified edit
    patch_ok = await client.patch(
        f"/projects/{project_id}/claims/{store_claim['id']}",
        json={
            "claim_text": "Modern online store",
            "quote": "online store",
            "sentence_id": "M1.S1",
            "dimension": "goals_product",
            "owner": "builder",
            "proposed_classification": "Confirmed",
        },
        headers=headers,
    )
    assert patch_ok.status_code == 200, patch_ok.text
    assert patch_ok.json()["gate_status"] == "verified"

    # 4b. Overreach / contradiction edit gets rejected and stored in blocked_suggestions
    patch_bad = await client.patch(
        f"/projects/{project_id}/claims/{store_claim['id']}",
        json={
            "claim_text": "Create customer accounts",
            "quote": "No customer accounts.",
            "sentence_id": "M1.S3",
            "dimension": "authentication_access",
            "owner": "builder",
            "proposed_classification": "Confirmed",
        },
        headers=headers,
    )
    assert patch_bad.status_code == 200, patch_bad.text
    assert patch_bad.json()["gate_status"] == "rejected"
    assert patch_bad.json()["blocked_suggestion"] is not None

    # 5. GET /projects/{id}/questions/text
    qtext_resp = await client.get(f"/projects/{project_id}/questions/text", headers=headers)
    assert qtext_resp.status_code == 200
    assert qtext_resp.json()["count"] == len(workspace["questions"])
    assert "1." in qtext_resp.json()["text"]

    # 6. POST /projects/{id}/approve (keeps open Missing/Unclear as to_be_confirmed + idempotent)
    approve_headers = {**headers, "Idempotency-Key": "approve-v1"}
    app_resp = await client.post(
        f"/projects/{project_id}/approve",
        json={"approved_by": "freelancer@example.com"},
        headers=approve_headers,
    )
    assert app_resp.status_code == 200, app_resp.text
    v1 = app_resp.json()
    assert v1["number"] == 1
    assert len(v1["snapshot"]["to_be_confirmed"]) > 0
    # Hypotheses must NEVER leak into baseline snapshot
    assert "idempotency" not in str(v1["snapshot"]).lower()

    app_repeat = await client.post(
        f"/projects/{project_id}/approve",
        json={"approved_by": "freelancer@example.com"},
        headers=approve_headers,
    )
    assert app_repeat.status_code == 200
    assert app_repeat.json()["id"] == v1["id"]

    # 7. DELETE /projects/{id}
    del_resp = await client.delete(f"/projects/{project_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    after_del = await client.get(f"/projects/{project_id}", headers=headers)
    assert after_del.status_code == 404


async def test_auth_cross_project_and_conflict_blocks_approval(
    api_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """Missing/wrong/cross-project tokens are rejected; active conflict blocks approval (409)."""
    client, created_ids = api_client

    p1 = (await client.post("/projects", json={"title": "Project One"})).json()
    p2 = (await client.post("/projects", json={"title": "Project Two"})).json()
    created_ids.extend([uuid.UUID(p1["id"]), uuid.UUID(p2["id"])])

    # Missing token -> 401
    no_tok = await client.get(f"/projects/{p1['id']}")
    assert no_tok.status_code == 401
    assert no_tok.json()["error"]["code"] == "missing_project_token"

    # Cross-project access (Project Two's token on Project One's UUID) -> 403
    cross = await client.get(
        f"/projects/{p1['id']}",
        headers={"Authorization": f"Bearer {p2['access_token']}"},
    )
    assert cross.status_code == 403
    assert cross.json()["error"]["code"] == "invalid_project_token"

    # Analyze Project One, then insert an open Conflict in Postgres and verify approve -> 409
    await client.post(
        f"/projects/{p1['id']}/analyze",
        json={"raw_text": GOLDEN_M1, "sender": "client"},
        headers={"X-Project-Token": p1["access_token"]},
    )

    engine = create_engine(TEST_DATABASE_URL)
    factory = create_session_factory(engine)
    async with factory() as session:
        ev_res = await session.execute(
            select(Evidence.id)
            .join(Claim, Evidence.claim_id == Claim.id)
            .where(Claim.project_id == uuid.UUID(p1["id"]))
            .limit(2)
        )
        evs = ev_res.scalars().all()
        assert len(evs) == 2
        session.add(
            Conflict(
                project_id=uuid.UUID(p1["id"]),
                evidence_a_id=evs[0],
                evidence_b_id=evs[1],
                status="open",
            )
        )
        await session.commit()
    await engine.dispose()

    blocked_approve = await client.post(
        f"/projects/{p1['id']}/approve",
        json={"approved_by": "freelancer"},
        headers={"X-Project-Token": p1["access_token"]},
    )
    assert blocked_approve.status_code == 409
    assert blocked_approve.json()["error"]["code"] == "active_conflict_blocks_approval"


async def test_request_limits_expired_token_and_rate_limit(
    api_client: tuple[httpx.AsyncClient, list[uuid.UUID]],
) -> None:
    """Reject empty/oversized messages (422), oversized body (413), expired token (403), and 429."""
    client, created_ids = api_client
    p = (await client.post("/projects", json={"title": "Limits Test"})).json()
    created_ids.append(uuid.UUID(p["id"]))
    headers = {"X-Project-Token": p["access_token"]}

    # Empty message -> 422
    empty_resp = await client.post(
        f"/projects/{p['id']}/analyze",
        json={"raw_text": "   ", "sender": "client"},
        headers=headers,
    )
    assert empty_resp.status_code == 422
    assert empty_resp.json()["error"]["code"] == "invalid_message"

    # > 8,000 char message -> 422
    oversized_msg = await client.post(
        f"/projects/{p['id']}/analyze",
        json={"raw_text": "a" * 8001, "sender": "client"},
        headers=headers,
    )
    assert oversized_msg.status_code == 422
    assert oversized_msg.json()["error"]["code"] == "invalid_message"

    # Oversized HTTP request (> 65536 bytes) -> 413
    huge_payload = '{"title": "' + ("x" * 70000) + '"}'
    too_large = await client.post(
        "/projects",
        content=huge_payload,
        headers={"Content-Type": "application/json"},
    )
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "request_too_large"

    # Expired token -> 403
    engine = create_engine(TEST_DATABASE_URL)
    factory = create_session_factory(engine)
    async with factory() as session:
        await session.execute(
            text("UPDATE projects SET expires_at = :exp WHERE id = :id"),
            {"exp": datetime.now(UTC) - timedelta(hours=1), "id": uuid.UUID(p["id"])},
        )
        await session.commit()
    await engine.dispose()

    exp_resp = await client.get(f"/projects/{p['id']}", headers=headers)
    assert exp_resp.status_code == 403
    assert exp_resp.json()["error"]["code"] == "project_token_expired"


async def test_rate_limit_enforced_per_ip() -> None:
    """Per-IP rate limiter returns 429 with Retry-After and consistent error payload."""
    app = create_app()
    app.state.rate_limiter.set_limit(2)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r1 = await client.get(f"/projects/{uuid.uuid4()}")
        r2 = await client.get(f"/projects/{uuid.uuid4()}")
        r3 = await client.get(f"/projects/{uuid.uuid4()}")
        assert r1.status_code == 401
        assert r2.status_code == 401
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers
        assert r3.json()["error"]["code"] == "rate_limited"
