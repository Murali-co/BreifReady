"""Tests for Requirements 1-3 and 5: divergence priority ratings, staff access, wording, dates."""

from __future__ import annotations

import json
from typing import Any

from app.config import Settings
from app.llm.client import CallBudget, LLMClient
from app.pipeline.normalizer import normalize_message
from app.pipeline.orchestrator import build_question_candidates, run_analysis_pipeline
from app.pipeline.ranker import QuestionCandidate, rank_and_word_questions
from app.pipeline.verifier import ClaimInput, verify_claim


class _ScriptedInvoker:
    def __init__(self, responses: list[tuple[str, int]]) -> None:
        self._responses = list(responses)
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


def _live_settings() -> Settings:
    return Settings(
        llm_mode="live",
        gemini_api_key="test-key-not-real",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_model="gemini-3.1-flash-lite",
    )


async def test_divergence_ratings_used_for_question_priority_within_4_calls() -> None:
    """Req 1: Gemini rates impact/risk/effort/pairs in divergence call within 4-call cap."""
    text = "Build a bistro site with a flexible booking tool and modern styling."
    msg = normalize_message(text, turn_number=1, sender="client")

    extraction_json = json.dumps(
        {
            "candidates": [
                {
                    "claim_text": "modern styling",
                    "quote": "modern styling",
                    "sentence_id": "M1.S1",
                    "occurrence": 1,
                    "proposed_classification": "Unclear",
                    "dimension": "design_style",
                    "owner": "builder",
                },
                {
                    "claim_text": "flexible booking tool",
                    "quote": "flexible booking tool",
                    "sentence_id": "M1.S1",
                    "occurrence": 1,
                    "proposed_classification": "Unclear",
                    "dimension": "features_actions",
                    "owner": "builder",
                },
            ]
        }
    )
    divergence_json = json.dumps(
        {
            "decisions": [
                {
                    "decision_key": "design_style_scope",
                    "dimension": "design_style",
                    "impact": 1,
                    "risk": 1,
                    "effort": 4,
                    "scenario_pairs": ["A-B"],
                    "interpretations": [
                        {
                            "tier": "Minimal",
                            "summary": "Clean layout",
                            "complexity": "low",
                            "risk": "Low risk",
                        },
                        {
                            "tier": "Intermediate",
                            "summary": "Custom palette",
                            "complexity": "medium",
                            "risk": "Medium risk",
                        },
                    ],
                },
                {
                    "decision_key": "booking_scope",
                    "dimension": "features_actions",
                    "impact": 5,
                    "risk": 5,
                    "effort": 1,
                    "scenario_pairs": ["A-B", "A-C", "B-C"],
                    "interpretations": [
                        {
                            "tier": "Minimal",
                            "summary": "Email request form",
                            "complexity": "low",
                            "risk": "Low risk",
                        },
                        {
                            "tier": "Intermediate",
                            "summary": "Time slot picker",
                            "complexity": "medium",
                            "risk": "Medium risk",
                        },
                        {
                            "tier": "Comprehensive",
                            "summary": "Live table map",
                            "complexity": "high",
                            "risk": "High risk",
                        },
                    ],
                },
            ]
        }
    )
    wording_json = json.dumps(
        {
            "questions": [
                {
                    "key": "booking_scope",
                    "text": "How should diners book a table at your bistro?",
                    "bounded_options": [
                        "Simple email request form",
                        "Pick a date and time slot",
                        "Live table availability map",
                    ],
                },
                {
                    "key": "design_style_scope",
                    "text": "What look fits your bistro best?",
                    "bounded_options": ["Clean template look", "Custom brand colors"],
                },
            ]
        }
    )

    invoker = _ScriptedInvoker([(extraction_json, 40), (divergence_json, 50), (wording_json, 30)])
    llm = LLMClient(settings=_live_settings(), invoker=invoker)
    result = await run_analysis_pipeline(messages=[msg], llm_client=llm)

    assert result.llm_calls == 3
    assert result.template_fallbacks == ()
    assert result.is_verified_live is True
    assert result.ranking.questions[0].key == "booking_scope"
    assert result.ranking.questions[0].ratings["impact"] == 5.0
    assert result.ranking.questions[0].ratings["risk"] == 5.0
    assert result.ranking.questions[0].score > result.ranking.questions[1].score


async def test_invalid_divergence_ratings_use_labelled_fallback() -> None:
    """Req 1: Invalid/missing Gemini priority ratings fall back to config table with label."""
    text = "Build a bistro site with modern styling."
    msg = normalize_message(text, turn_number=1, sender="client")

    extraction_json = json.dumps(
        {
            "candidates": [
                {
                    "claim_text": "modern styling",
                    "quote": "modern styling",
                    "sentence_id": "M1.S1",
                    "occurrence": 1,
                    "proposed_classification": "Unclear",
                    "dimension": "design_style",
                    "owner": "builder",
                }
            ]
        }
    )
    divergence_json = json.dumps(
        {
            "decisions": [
                {
                    "decision_key": "design_style_scope",
                    "dimension": "design_style",
                    "impact": 99,
                    "risk": 2,
                    "effort": 1,
                    "scenario_pairs": ["A-B"],
                    "interpretations": [
                        {
                            "tier": "Minimal",
                            "summary": "Clean layout",
                            "complexity": "low",
                            "risk": "Low risk",
                        },
                        {
                            "tier": "Intermediate",
                            "summary": "Custom palette",
                            "complexity": "medium",
                            "risk": "Medium risk",
                        },
                    ],
                }
            ]
        }
    )
    wording_json = json.dumps(
        {
            "questions": [
                {
                    "key": "design_style_scope",
                    "text": "What style fits your bistro?",
                    "bounded_options": ["Clean layout", "Custom palette"],
                }
            ]
        }
    )

    invoker = _ScriptedInvoker([(extraction_json, 40), (divergence_json, 50), (wording_json, 30)])
    llm = LLMClient(settings=_live_settings(), invoker=invoker)
    result = await run_analysis_pipeline(messages=[msg], llm_client=llm)

    assert "question_priority" in result.template_fallbacks
    assert result.is_verified_live is False


async def test_never_asks_stated_dimension_and_adds_staff_access_question() -> None:
    """Req 2: Confirmed dimensions are skipped; staff/admin features add access question."""
    text = (
        "Use Stripe Checkout. Staff should be able to view all bookings. "
        "Make the layout modern."
    )
    msg = normalize_message(text, turn_number=1, sender="client")
    v_pay = verify_claim(
        ClaimInput(
            claim_text="Use Stripe Checkout.",
            quote="Use Stripe Checkout",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="integrations_payments",
            owner="builder",
        ),
        [msg],
    )
    v_staff = verify_claim(
        ClaimInput(
            claim_text="Staff should be able to view all bookings.",
            quote="Staff should be able to view all bookings",
            sentence_id="M1.S2",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="features_actions",
            owner="builder",
        ),
        [msg],
    )

    from app.pipeline.divergence import (
        DecisionDivergence,
        DivergenceResult,
        ScenarioInterpretation,
    )

    div = DivergenceResult(
        decisions=(
            DecisionDivergence(
                decision_key="payment_choice",
                dimension="integrations_payments",
                scenarios=(
                    ScenarioInterpretation(
                        tier="Minimal",
                        summary="Stripe",
                        complexity="low",
                        risk="Low",
                    ),
                ),
                pairwise_differences=(),
            ),
        ),
        rejected_scenarios=(),
        mode="live",
        is_verified_live=True,
        model="gemini-3.5-flash-lite",
        calls_used=1,
        tokens=10,
        latency_ms=10.0,
    )

    candidates = build_question_candidates(verified_claims=[v_pay, v_staff], divergence=div)
    keys = [c.key for c in candidates]
    assert "payment_choice" not in keys
    assert "staff_admin_access" in keys


async def test_wording_caps_options_under_12_words_and_passes_client_context() -> None:
    """Req 3: Options are strictly <12 words and client_context is passed to wording LLM."""
    wording_json = json.dumps(
        {
            "questions": [
                {
                    "key": "menu_format",
                    "text": "How would you like to share your dinner menu online?",
                    "bounded_options": [
                        "One simple page listing all your dishes and prices with "
                        "clear sections for starters and mains",
                        "Filterable menu by dietary needs",
                    ],
                }
            ]
        }
    )
    invoker = _ScriptedInvoker([(wording_json, 25)])
    llm = LLMClient(settings=_live_settings(), invoker=invoker)
    res = await rank_and_word_questions(
        candidates=[
            QuestionCandidate(
                key="menu_format",
                decision_key="menu_format",
                dimension="pages_screens",
                pairs=("A-B", "A-C", "B-C"),
                template_text="How should the menu work?",
                template_options=("Simple list", "Filterable menu"),
            )
        ],
        llm_client=llm,
        budget=CallBudget(),
        client_context="- [Confirmed] (goals_product) Spice Garden restaurant website",
    )

    assert "Spice Garden" in invoker.calls[0]["user_content"]
    for opt in res.questions[0].options:
        assert len(opt.split()) < 12


def test_relative_dates_flagged_as_unclear() -> None:
    """Req 5: Relative/unanchored dates require an exact calendar date."""
    for phrase in ("next week", "by Friday", "before Easter"):
        text = f"We will share the photos {phrase}."
        msg = normalize_message(text, turn_number=1, sender="client")
        res = verify_claim(
            ClaimInput(
                claim_text=text,
                quote=text.rstrip("."),
                sentence_id="M1.S1",
                occurrence=1,
                proposed_classification="Confirmed",
                dimension="timeline",
                owner="client",
            ),
            [msg],
        )
        assert res.classification == "Unclear"
        assert "exact calendar date" in res.reason.lower()

    exact_text = "Launch by 8 May 2027."
    exact_msg = normalize_message(exact_text, turn_number=1, sender="client")
    exact_res = verify_claim(
        ClaimInput(
            claim_text=exact_text,
            quote="Launch by 8 May 2027",
            sentence_id="M1.S1",
            occurrence=1,
            proposed_classification="Confirmed",
            dimension="timeline",
            owner="builder",
        ),
        [exact_msg],
    )
    assert exact_res.classification == "Confirmed"
