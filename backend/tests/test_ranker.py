"""Phase 5 tests: Question ranker golden scores/order, conflicts rank 1, cap 5, fallback."""

from pathlib import Path

from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.config import Settings
from app.llm.client import CallBudget, LLMClient, ReplayStore
from app.pipeline.ranker import (
    MAX_QUESTIONS,
    QuestionCandidate,
    rank_and_word_questions,
    resolve_question_answer,
)


def _golden_m1_candidates() -> list[QuestionCandidate]:
    return [
        QuestionCandidate(
            key="dashboard_actions",
            decision_key="admin_dashboard",
            dimension="pages_screens",
            pairs=("A-B", "A-C", "B-C"),
            template_text="Which actions should the admin dashboard support?",
            template_options=("View paid orders only", "Dispatch + tracking", "Full refunds"),
            impact=3,
            risk=3,
            effort=1,
        ),
        QuestionCandidate(
            key="checkout_provider",
            decision_key="checkout_provider",
            dimension="integrations_payments",
            pairs=("A-B", "A-C", "B-C"),
            template_text="Which hosted checkout provider should be used?",
            template_options=("Stripe Checkout", "PayPal Checkout"),
            impact=3,
            risk=2,
            effort=1,
        ),
        QuestionCandidate(
            key="launch_date_and_photos",
            decision_key="timeline_and_photos",
            dimension="timeline",
            pairs=("A-B", "A-C", "B-C"),
            template_text="What is the target launch date and when will photos arrive?",
            template_options=("Target date set, photos ready", "Target date flexible"),
            impact=3,
            risk=2,
            effort=1,
        ),
        QuestionCandidate(
            key="refund_subquestion",
            decision_key="admin_dashboard",
            dimension="features_actions",
            pairs=("A-C", "B-C"),
            template_text="Should admins process refunds in the dashboard?",
            template_options=("Yes", "No"),
            impact=2,
            risk=3,
            effort=1,
        ),
        QuestionCandidate(
            key="dispatch_subquestion",
            decision_key="admin_dashboard",
            dimension="features_actions",
            pairs=("A-B", "B-C"),
            template_text="Do staff need order dispatch status updates?",
            template_options=("Yes", "No"),
            impact=2,
            risk=2,
            effort=1,
        ),
        QuestionCandidate(
            key="admin_auth",
            decision_key="admin_auth",
            dimension="authentication_access",
            pairs=("A-B", "A-C", "B-C"),
            template_text="Who signs in to admin and how?",
            template_options=("Single admin email/password", "Role-based SSO"),
            impact=2,
            risk=2,
            effort=1.5,
        ),
        QuestionCandidate(
            key="signoff_and_modern_ref",
            decision_key="signoff_and_style",
            dimension="acceptance_signoff",
            pairs=("A-B", "A-C"),
            template_text="Who signs off launch and what references illustrate 'modern'?",
            template_options=("Founder sign-off with links", "Stakeholder committee"),
            impact=2,
            risk=2,
            effort=1.5,
        ),
        QuestionCandidate(
            key="extra_low_priority",
            decision_key="platforms",
            dimension="platforms_devices",
            pairs=("A-B",),
            template_text="Which desktop browsers must be supported?",
            template_options=("Latest Evergreen", "Include Safari 16"),
            impact=1,
            risk=1,
            effort=2,
        ),
    ]


async def test_golden_m1_question_scores_order_suppression_and_cap() -> None:
    """Reproduces every golden score, order, tie-break, suppression, and cap=5."""
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"
    client = LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=ReplayStore(replay_dir=replay_dir),
    )
    budget = CallBudget()
    res = await rank_and_word_questions(
        candidates=_golden_m1_candidates(),
        llm_client=client,
        budget=budget,
        replay_key="question_wording_golden_m1",
    )

    assert len(res.questions) == MAX_QUESTIONS == 5
    assert res.calls_used == 1
    assert res.wording_mode == "replay"
    assert res.is_verified_live is False

    observed = [(q.rank, q.key, q.score) for q in res.questions]
    assert observed == [
        (1, "dashboard_actions", 9.00),
        (2, "checkout_provider", 6.00),
        (3, "launch_date_and_photos", 6.00),
        (4, "admin_auth", 2.67),
        (5, "signoff_and_modern_ref", 1.78),
    ]

    suppressed_observed = {s.key: s.score for s in res.suppressed}
    assert suppressed_observed == {
        "refund_subquestion": 4.00,
        "dispatch_subquestion": 2.67,
    }

    for q in res.questions:
        assert q.options[-2:] == ("Other", "Not sure")

    assert resolve_question_answer("Not sure") == "open"
    assert resolve_question_answer("Stripe Checkout") == "resolved"


async def test_active_conflict_always_forces_rank_1_and_cap_5() -> None:
    """Active conflict forces rank 1 even with lower numeric score; >5 is impossible."""
    candidates = _golden_m1_candidates()
    candidates.append(
        QuestionCandidate(
            key="refund_conflict",
            decision_key="refund_conflict",
            dimension="budget_revisions_maintenance",
            pairs=("A-B",),
            template_text=(
                "Earlier message disallowed refunds, latest allows them. Which rule applies?"
            ),
            template_options=("Allow manager refunds", "View-only no refunds"),
            has_active_conflict=True,
            impact=1,
            risk=1,
            effort=3,
        )
    )

    res = await rank_and_word_questions(candidates=candidates)
    assert len(res.questions) == 5
    assert res.questions[0].rank == 1
    assert res.questions[0].key == "refund_conflict"
    assert res.questions[0].has_active_conflict is True
    assert res.questions[1].key == "dashboard_actions"


async def test_llm_failure_falls_back_to_templates() -> None:
    """If LLM wording call fails (429/disabled/exhausted), deterministic templates are used."""
    class FailingInvoker:
        async def generate(
            self,
            *,
            model: str,
            system_instruction: str,
            user_content: str,
            response_schema: type[BaseModel],
            timeout_seconds: float,
        ) -> tuple[str, int]:
            raise genai_errors.APIError(429, {"error": {"message": "rate limit"}})

    client = LLMClient(
        settings=Settings(
            llm_mode="live",
            gemini_api_key="dummy-key",
            gemini_model="gemini-3.5-flash-lite",
            gemini_fallback_model="gemini-2.5-flash",
        ),
        invoker=FailingInvoker(),
        backoff_base_seconds=0.0,
    )
    res = await rank_and_word_questions(
        candidates=_golden_m1_candidates(),
        llm_client=client,
        budget=CallBudget(max_calls=2),
    )

    assert len(res.questions) == 5
    assert res.wording_mode == "template"
    assert res.is_verified_live is False
    assert all(q.wording_source == "template" for q in res.questions)
    assert res.questions[0].text == "Which actions should the admin dashboard support?"
    assert res.questions[0].options[-2:] == ("Other", "Not sure")
