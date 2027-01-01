"""Failing-first tests using the REAL ONNX NLI model for Requirements 1-4."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.projects import get_llm_client
from app.config import Settings
from app.llm.client import LLMClient
from app.main import create_app
from app.pipeline.multiturn import find_contradictions, is_explicit_resolution_message
from app.pipeline.nli import get_nli_model
from app.pipeline.normalizer import normalize_message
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
        self.calls.append(
            {
                "model": model,
                "system_instruction": system_instruction,
                "user_content": user_content,
            }
        )
        return self._responses.pop(0)


@pytest_asyncio.fixture
async def real_nli_api_client() -> AsyncGenerator[
    tuple[httpx.AsyncClient, list[tuple[str, int]], list[uuid.UUID]], None
]:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    app = create_app()
    scripted_responses: list[tuple[str, int]] = []
    invoker = _ScriptedInvoker(scripted_responses)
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
            yield client, scripted_responses, created_ids
    finally:
        app.dependency_overrides.clear()
        engine = create_async_engine(TEST_DATABASE_URL, future=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                from sqlalchemy import delete

                from app.db.models import Project

                for pid in created_ids:
                    await session.execute(delete(Project).where(Project.id == pid))
                await session.commit()
        finally:
            await engine.dispose()


def test_real_nli_restaurant_conflict_hits_exclusion_not_book_table() -> None:
    """Req 1: Real NLI matches pickup ordering against 'No online food ordering'."""
    nli = get_nli_model()
    assert nli.is_available, "Real ONNX NLI model must be available for this test."

    m1_text = (
        "Hi, we run a small restaurant called Spice Garden and need a clean, user-friendly "
        "website where customers can see our menu and book a table. Staff should be able to "
        "view all bookings. No online food ordering for now. We will send the menu and food "
        "photos next week. Please launch soon."
    )
    m2_text = "Actually, we do want customers to order food online for pickup."
    m1 = normalize_message(m1_text, turn_number=1, sender="client")
    m2 = normalize_message(m2_text, turn_number=2, sender="client")

    v_menu_book = verify_claim(
        ClaimInput(
            claim_text="customers can see our menu and book a table",
            quote="customers can see our menu and book a table",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [m1],
        nli=nli,
    )
    v_excl = verify_claim(
        ClaimInput(
            claim_text="No online food ordering for now.",
            quote="No online food ordering for now",
            sentence_id="M1.S3",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [m1],
        nli=nli,
    )
    assert v_menu_book.evidence is not None
    assert v_excl.evidence is not None

    # Deliberately put 'book a table' FIRST in existing_claims!
    existing = [
        {
            "claim_id": "claim_book",
            "claim_text": v_menu_book.claim_text,
            "full_clause": v_menu_book.evidence.full_clause,
            "is_exclusion": False,
            "dimension": v_menu_book.dimension,
            "evidence_id": "ev_book",
        },
        {
            "claim_id": "claim_no_order",
            "claim_text": v_excl.claim_text,
            "full_clause": v_excl.evidence.full_clause,
            "is_exclusion": True,
            "dimension": v_excl.dimension,
            "evidence_id": "ev_no_order",
        },
    ]

    v_new = verify_claim(
        ClaimInput(
            claim_text="customers want to order food online for pickup",
            quote="customers to order food online for pickup",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [m2],
        nli=nli,
    )
    contradictions = find_contradictions(
        existing_claims=existing,
        new_results=[v_new],
        nli=nli,
    )
    assert len(contradictions) == 1
    assert contradictions[0].old_claim_id == "claim_no_order"

    # Non-conflict check: adding vegetarian filter on menu must NOT conflict
    m2_non = normalize_message(
        "Customers can also filter the menu by vegetarian dishes.",
        turn_number=2,
        sender="client",
    )
    v_non = verify_claim(
        ClaimInput(
            claim_text="filter the menu by vegetarian dishes",
            quote="filter the menu by vegetarian dishes",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [m2_non],
        nli=nli,
    )
    assert find_contradictions(existing_claims=existing, new_results=[v_non], nli=nli) == []


def test_natural_resolution_reply_without_magic_phrase() -> None:
    """Req 3: Natural reply like 'yes, add pickup ordering' resolves when conflict is open."""
    assert is_explicit_resolution_message(
        "yes, add pickup ordering", has_open_conflicts=True
    ) is True
    assert is_explicit_resolution_message(
        "yes, add pickup ordering", has_open_conflicts=False
    ) is False


async def test_reply_regenerates_scenarios_questions_counts_once_and_resolves_naturally(
    real_nli_api_client: tuple[httpx.AsyncClient, list[tuple[str, int]], list[uuid.UUID]],
) -> None:
    """Reqs 1-4 end-to-end with real NLI + Postgres."""
    client, responses, created_ids = real_nli_api_client
    p = (await client.post("/projects", json={"title": "Spice Garden"})).json()
    pid, tok = p["id"], p["access_token"]
    created_ids.append(uuid.UUID(pid))
    hdr = {"X-Project-Token": tok}

    m1_text = (
        "Hi, we run a small restaurant called Spice Garden and need a clean, user-friendly "
        "website where customers can see our menu and book a table. Staff should be able to "
        "view all bookings. No online food ordering for now. We will send the menu and food "
        "photos next week. Please launch soon."
    )
    # Turn 1 (M1): extraction + divergence + wording
    responses.extend(
        [
            (
                json.dumps(
                    {
                        "candidates": [
                            {
                                "claim_text": "customers can see our menu and book a table",
                                "quote": "customers can see our menu and book a table",
                                "sentence_id": "M1.S1",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            },
                            {
                                "claim_text": "No online food ordering for now.",
                                "quote": "No online food ordering for now",
                                "sentence_id": "M1.S3",
                                "occurrence": 1,
                                "proposed_classification": "Confirmed",
                                "dimension": "features_actions",
                                "owner": "builder",
                            },
                            {
                                "claim_text": "Please launch soon.",
                                "quote": "Please launch soon",
                                "sentence_id": "M1.S5",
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
            (
                json.dumps(
                    {
                        "decisions": [
                            {
                                "decision_key": "launch_timeline",
                                "dimension": "timeline",
                                "impact": 4,
                                "risk": 3,
                                "effort": 2,
                                "scenario_pairs": ["A-B", "A-C"],
                                "interpretations": [
                                    {
                                        "tier": "Minimal",
                                        "summary": "Basic menu launch",
                                        "complexity": "low",
                                        "risk": "Low risk",
                                    },
                                    {
                                        "tier": "Intermediate",
                                        "summary": "Menu and booking launch",
                                        "complexity": "medium",
                                        "risk": "Medium risk",
                                    },
                                ],
                            }
                        ]
                    }
                ),
                40,
            ),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "launch_timeline",
                                "text": (
                                    "What exact launch date are you aiming for at Spice Garden?"
                                ),
                                "bounded_options": [
                                    "Within two weeks",
                                    "Next month",
                                    "Pick an exact calendar date",
                                ],
                            }
                        ]
                    }
                ),
                30,
            ),
        ]
    )

    r1 = await client.post(
        f"/projects/{pid}/analyze",
        headers=hdr,
        json={"raw_text": m1_text, "sender": "client"},
    )
    assert r1.status_code == 200

    # Turn 2 (M2 conflict): extraction + divergence + wording
    m2_text = "Actually, we do want customers to order food online for pickup."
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
            (
                json.dumps(
                    {
                        "decisions": [
                            {
                                "decision_key": "online_pickup_conflict",
                                "dimension": "features_actions",
                                "impact": 5,
                                "risk": 4,
                                "effort": 2,
                                "scenario_pairs": ["A-B", "A-C", "B-C"],
                                "interpretations": [
                                    {
                                        "tier": "Minimal",
                                        "summary": "Keep online ordering excluded",
                                        "complexity": "low",
                                        "risk": "Low risk",
                                    },
                                    {
                                        "tier": "Intermediate",
                                        "summary": "Add pickup ordering only",
                                        "complexity": "medium",
                                        "risk": "Medium risk",
                                    },
                                ],
                            }
                        ]
                    }
                ),
                40,
            ),
            (
                json.dumps(
                    {
                        "questions": [
                            {
                                "key": "conflict_1",
                                "text": (
                                    "Should we add online pickup ordering or keep "
                                    "online ordering excluded?"
                                ),
                                "bounded_options": [
                                    "Add online pickup ordering",
                                    "Keep online ordering excluded",
                                ],
                            }
                        ]
                    }
                ),
                30,
            ),
        ]
    )

    r2 = await client.post(
        f"/projects/{pid}/reply",
        headers=hdr,
        json={"raw_text": m2_text, "sender": "client", "question_answers": []},
    )
    assert r2.status_code == 200
    w2 = r2.json()

    # Req 1: Old exclusion must be marked conflicted, and NOT remain in confirmed exclusions
    assert len(w2["brief_summary"]["exclusions"]) == 0
    assert any(
        "No online food ordering" in c["claim_text"]
        and c["subtype"] == "Unclear • Conflict Flagged"
        for c in w2["claims"]
    )
    # Req 4: Count each open item once (1 timeline + 2 unmapped M1 sentences + 1 conflict = 4)
    assert w2["blockers_count"] == 4
    # Req 2: Regenerated scenarios & conflict question options
    assert any(h["decision_key"] == "online_pickup_conflict" for h in w2["hypotheses"])
    q1 = w2["questions"][0]
    assert "pickup" in q1["text"].lower()
    assert "Confirm exact requirement" not in q1["options"]

    # Turn 3 (M3 natural resolution): "yes, add pickup ordering" -> 8-area impact preview
    m3_text = "yes, add pickup ordering"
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
                            {"area": "Frontend", "impact": "Add pickup menu & cart UI"},
                            {"area": "Backend", "impact": "Add pickup order endpoint"},
                            {"area": "Database", "impact": "Store pickup orders"},
                            {"area": "Permissions/Security", "impact": "Staff view pickup orders"},
                            {"area": "External Dependencies", "impact": "No delivery API needed"},
                            {"area": "Testing", "impact": "Test pickup order flow"},
                            {"area": "Delivery Commitments", "impact": "Confirm launch date"},
                            {
                                "area": "Existing Project Scope",
                                "impact": "Retire no-ordering exclusion",
                            },
                        ]
                    }
                ),
                50,
            ),
            (json.dumps({"decisions": []}), 15),
            (json.dumps({"questions": []}), 15),
        ]
    )

    r3 = await client.post(
        f"/projects/{pid}/reply",
        headers=hdr,
        json={"raw_text": m3_text, "sender": "client", "question_answers": []},
    )
    assert r3.status_code == 200
    w3 = r3.json()
    assert len(w3["proposed_changes"]) == 1
    assert len(w3["proposed_changes"][0]["impact_preview"]) == 8
    assert w3["versions"] == []  # Still waits for explicit human approval


def test_real_nli_clinic_and_store_conflict_and_non_conflict() -> None:
    """Test one conflict and one non-conflict each for Clinic and Store with real NLI."""
    nli = get_nli_model()
    assert nli.is_available

    # 1. Clinic: conflict vs non-conflict
    clinic_m1 = normalize_message(
        "Build a clinic website with doctor profiles and an appointment request form. "
        "Do not store patient medical records online.",
        turn_number=1,
        sender="client",
    )
    c_form = verify_claim(
        ClaimInput(
            claim_text="appointment request form",
            quote="appointment request form",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [clinic_m1],
        nli=nli,
    )
    c_excl = verify_claim(
        ClaimInput(
            claim_text="Do not store patient medical records online.",
            quote="Do not store patient medical records online",
            sentence_id="M1.S2",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="content_data_ownership",
            owner="builder",
        ),
        [clinic_m1],
        nli=nli,
    )
    assert c_form.evidence is not None and c_excl.evidence is not None
    clinic_existing = [
        {
            "claim_id": "c_form",
            "claim_text": c_form.claim_text,
            "full_clause": c_form.evidence.full_clause,
            "is_exclusion": False,
            "dimension": c_form.dimension,
            "evidence_id": "ev_c_form",
        },
        {
            "claim_id": "c_excl",
            "claim_text": c_excl.claim_text,
            "full_clause": c_excl.evidence.full_clause,
            "is_exclusion": True,
            "dimension": c_excl.dimension,
            "evidence_id": "ev_c_excl",
        },
    ]

    clinic_conflict_m2 = normalize_message(
        "Actually, store patient medical records online for doctors to view.",
        turn_number=2,
        sender="client",
    )
    c_conflict = verify_claim(
        ClaimInput(
            claim_text="store patient medical records online for doctors to view",
            quote="store patient medical records online for doctors to view",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="content_data_ownership",
            owner="builder",
        ),
        [clinic_conflict_m2],
        nli=nli,
    )
    clinic_contr = find_contradictions(
        existing_claims=clinic_existing,
        new_results=[c_conflict],
        nli=nli,
    )
    assert len(clinic_contr) == 1
    assert clinic_contr[0].old_claim_id == "c_excl"

    clinic_nonconflict_m2 = normalize_message(
        "Appointment requests should email the front desk only.",
        turn_number=2,
        sender="client",
    )
    c_non = verify_claim(
        ClaimInput(
            claim_text="Appointment requests should email the front desk only.",
            quote="Appointment requests should email the front desk only",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [clinic_nonconflict_m2],
        nli=nli,
    )
    assert find_contradictions(existing_claims=clinic_existing, new_results=[c_non], nli=nli) == []

    # 2. Store: conflict vs non-conflict
    store_m1 = normalize_message(
        "Show paid orders. No refunds in the dashboard. Use Stripe Checkout.",
        turn_number=1,
        sender="client",
    )
    s_orders = verify_claim(
        ClaimInput(
            claim_text="Show paid orders.",
            quote="Show paid orders",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [store_m1],
        nli=nli,
    )
    s_excl = verify_claim(
        ClaimInput(
            claim_text="No refunds in the dashboard.",
            quote="No refunds in the dashboard",
            sentence_id="M1.S2",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [store_m1],
        nli=nli,
    )
    assert s_orders.evidence is not None and s_excl.evidence is not None
    store_existing = [
        {
            "claim_id": "s_orders",
            "claim_text": s_orders.claim_text,
            "full_clause": s_orders.evidence.full_clause,
            "is_exclusion": False,
            "dimension": s_orders.dimension,
            "evidence_id": "ev_s_orders",
        },
        {
            "claim_id": "s_excl",
            "claim_text": s_excl.claim_text,
            "full_clause": s_excl.evidence.full_clause,
            "is_exclusion": True,
            "dimension": s_excl.dimension,
            "evidence_id": "ev_s_excl",
        },
    ]

    store_conflict_m2 = normalize_message(
        "Actually, let managers issue refunds from the dashboard.",
        turn_number=2,
        sender="client",
    )
    s_conflict = verify_claim(
        ClaimInput(
            claim_text="let managers issue refunds from the dashboard",
            quote="let managers issue refunds from the dashboard",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [store_conflict_m2],
        nli=nli,
    )
    store_contr = find_contradictions(
        existing_claims=store_existing,
        new_results=[s_conflict],
        nli=nli,
    )
    assert len(store_contr) == 1
    assert store_contr[0].old_claim_id == "s_excl"

    store_nonconflict_m2 = normalize_message(
        "Also include product SKU codes on the order receipt.",
        turn_number=2,
        sender="client",
    )
    s_non = verify_claim(
        ClaimInput(
            claim_text="include product SKU codes on the order receipt",
            quote="include product SKU codes on the order receipt",
            sentence_id="M2.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [store_nonconflict_m2],
        nli=nli,
    )
    assert find_contradictions(existing_claims=store_existing, new_results=[s_non], nli=nli) == []
