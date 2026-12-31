"""Phase 4 tests: Divergence A/B/C dashboard, exclusion filtering, and hypothesis isolation."""

from pathlib import Path
from typing import Any

from app.config import Settings
from app.llm.client import CallBudget, LLMClient, ReplayStore
from app.pipeline.divergence import (
    HypotheticalLeakError,
    assert_no_hypotheses_in_brief_or_snapshot,
    build_baseline_snapshot,
    generate_divergence,
)
from app.pipeline.normalizer import ResolvedEvidenceSpan
from app.pipeline.verifier import VerificationResult


def _sample_verified_m1() -> list[VerificationResult]:
    clause_m1 = (
        "We need a modern online store with a simple admin dashboard and hosted checkout"
    )
    return [
        VerificationResult(
            claim_text="Online store",
            dimension="goals_product",
            classification="Confirmed",
            status="verified",
            reason="Verified",
            evidence=ResolvedEvidenceSpan(
                message_id="M1",
                sentence_id="M1.S1",
                start=17,
                end=29,
                full_clause=clause_m1,
            ),
        ),
        VerificationResult(
            claim_text="No customer accounts",
            dimension="authentication_access",
            classification="Confirmed",
            subtype="Confirmed • Exclusion",
            status="verified",
            reason="Verified exclusion",
            evidence=ResolvedEvidenceSpan(
                message_id="M1",
                sentence_id="M1.S3",
                start=114,
                end=135,
                full_clause="No customer accounts.",
            ),
        ),
        VerificationResult(
            claim_text="Simple admin dashboard",
            dimension="pages_screens",
            classification="Unclear",
            status="verified",
            reason="Vague term: simple",
            evidence=ResolvedEvidenceSpan(
                message_id="M1",
                sentence_id="M1.S1",
                start=37,
                end=59,
                full_clause=clause_m1,
            ),
        ),
        VerificationResult(
            claim_text="Hosted checkout provider unspecified",
            dimension="integrations_payments",
            classification="Unclear",
            status="verified",
            reason="Provider unspecified",
            evidence=ResolvedEvidenceSpan(
                message_id="M1",
                sentence_id="M1.S1",
                start=64,
                end=79,
                full_clause=clause_m1,
            ),
        ),
    ]


async def test_golden_dashboard_abc_and_pairwise_diffs() -> None:
    """Dashboard table matches SPEC Section 6 A/B/C and computes pairwise diffs in 1 call."""
    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"
    client = LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=ReplayStore(replay_dir=replay_dir),
    )
    budget = CallBudget()
    verified = _sample_verified_m1()

    result = await generate_divergence(
        verified_claims=verified,
        llm_client=client,
        budget=budget,
        replay_key="divergence_golden_m1",
    )

    assert result.calls_used == 1
    assert budget.calls_used == 1
    assert result.mode == "replay"
    assert result.is_verified_live is False

    by_key = {d.decision_key: d for d in result.decisions}
    assert "admin_dashboard" in by_key
    assert "checkout_provider" in by_key

    dash = by_key["admin_dashboard"]
    assert [s.tier for s in dash.scenarios] == ["Minimal", "Intermediate", "Comprehensive"]

    a, b, c = dash.scenarios
    assert a.complexity == "low"
    assert "view paid orders only (read-only)" in a.summary.lower()
    assert any("single admin login" in p.lower() for p in a.permissions)

    assert b.complexity == "medium"
    assert "dispatch" in b.summary.lower() and "tracking id" in b.summary.lower()
    assert any("staff and viewer" in p.lower() for p in b.permissions)

    assert c.complexity == "high"
    assert "financial risk" in c.risk.lower()
    assert any("rbac" in p.lower() for p in c.permissions)
    assert any("refund api" in dep.lower() for dep in c.external_dependencies)
    assert any("idempotency" in arch.lower() for arch in c.architecture_and_db)

    assert [d.pair_key for d in dash.pairwise_differences] == ["A-B", "A-C", "B-C"]


async def test_rejects_scenario_reintroducing_excluded_customer_accounts() -> None:
    """Any scenario reintroducing customer accounts is rejected against 'No customer accounts'."""
    bad_payload: dict[str, Any] = {
        "decisions": [
            {
                "decision_key": "admin_dashboard",
                "dimension": "pages_screens",
                "interpretations": [
                    {
                        "tier": "Minimal",
                        "summary": "View paid orders only",
                        "core_features": ["View paid orders only"],
                        "permissions": ["Single admin login"],
                        "external_dependencies": [],
                        "architecture_and_db": ["Orders table"],
                        "testing": ["Order list tests"],
                        "complexity": "low",
                        "risk": "Low risk",
                    },
                    {
                        "tier": "Comprehensive",
                        "summary": "Portal with shopper customer accounts and self-service",
                        "core_features": ["Customer accounts login and order history"],
                        "permissions": ["Customer accounts role"],
                        "external_dependencies": [],
                        "architecture_and_db": ["Customer accounts table"],
                        "testing": ["Account registration tests"],
                        "complexity": "high",
                        "risk": "Contradicts no-account rule",
                    },
                ],
            }
        ]
    }

    client = LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=ReplayStore(entries={"divergence": bad_payload}),
    )
    result = await generate_divergence(
        verified_claims=_sample_verified_m1(),
        llm_client=client,
        budget=CallBudget(),
    )

    dash = result.decisions[0]
    assert [s.tier for s in dash.scenarios] == ["Minimal"]
    assert len(result.rejected_scenarios) == 1
    assert result.rejected_scenarios[0].tier == "Comprehensive"
    assert "No customer accounts" in result.rejected_scenarios[0].reason


async def test_hypothesis_text_cannot_leak_into_claims_checklist_or_snapshot() -> None:
    """Invariant 6: hypotheses can never be copied into claims, checklist, brief, or baseline."""
    import pytest

    replay_dir = Path(__file__).resolve().parents[2] / "eval" / "replay"
    client = LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=ReplayStore(replay_dir=replay_dir),
    )
    verified = _sample_verified_m1()
    div_result = await generate_divergence(
        verified_claims=verified,
        llm_client=client,
        budget=CallBudget(),
        replay_key="divergence_golden_m1",
    )

    # Clean snapshot works and contains no hypothesis items
    snapshot = build_baseline_snapshot(verified_claims=verified, hypotheses=div_result)
    assert len(snapshot["confirmed_brief"]) == 2
    serialized = str(snapshot).lower()
    assert "idempotency" not in serialized
    assert "tracking id" not in serialized

    # Attempting to pass ScenarioInterpretation or DecisionDivergence or dict with scenario fails
    with pytest.raises(HypotheticalLeakError):
        assert_no_hypotheses_in_brief_or_snapshot(
            [div_result.decisions[0].scenarios[0]], hypotheses=div_result
        )

    with pytest.raises(HypotheticalLeakError):
        assert_no_hypotheses_in_brief_or_snapshot(
            [{"claim_text": "Dispatch and order status with tracking ID", "evidence": None}],
            hypotheses=div_result,
        )

    with pytest.raises(HypotheticalLeakError):
        assert_no_hypotheses_in_brief_or_snapshot(
            [{"tier": "Comprehensive", "claim_text": "Refund API"}],
            hypotheses=div_result,
        )
