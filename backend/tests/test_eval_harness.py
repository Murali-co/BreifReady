"""Phase 11 tests: FreelanceScopeBench schema, dev threads, metric math, and report generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.metrics import F1Metric, RatioMetric, aggregate_results  # noqa: E402
from eval.run_eval import render_markdown_report, run_evaluation  # noqa: E402
from eval.schema import BenchManifest, BenchSlot, BenchThread, BenchTurn  # noqa: E402


def test_manifest_enforces_40_threads_and_domain_split_quotas() -> None:
    """Validate the canonical 40-slot manifest: 10 per domain, 12 dev / 28 test."""
    manifest_path = REPO_ROOT / "eval" / "bench" / "manifest.json"
    manifest = BenchManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest.slots) == 40

    domain_counts = {"website": 0, "store": 0, "dashboard": 0, "api": 0}
    split_counts = {"dev": 0, "test": 0}
    for slot in manifest.slots:
        domain_counts[slot.domain] += 1
        split_counts[slot.split] += 1
        if slot.split == "test":
            assert slot.status == "awaiting_human_authoring_and_freeze"
            assert slot.thread_file is None

    assert domain_counts == {"website": 10, "store": 10, "dashboard": 10, "api": 10}
    assert split_counts == {"dev": 12, "test": 28}


def test_schema_rejects_unfrozen_human_test_and_offset_mismatch() -> None:
    """Enforce frozen test-split rule and exact code-point quote offset matching."""
    with pytest.raises(ValueError, match="frozen"):
        BenchThread.model_validate(
            {
                "thread_id": "test_01",
                "title": "Test",
                "domain": "website",
                "split": "test",
                "frozen": False,
                "label_provenance": "human-labeled",
                "turns": [{"turn_number": 1, "sender": "client", "raw_text": "Hello world."}],
            }
        )

    with pytest.raises(ValueError, match="offset mismatch"):
        BenchTurn.model_validate(
            {
                "turn_number": 1,
                "sender": "client",
                "raw_text": "No customer accounts.",
                "expected_claims": [
                    {
                        "claim_text": "No customer accounts",
                        "classification": "Confirmed",
                        "dimension": "features_actions",
                        "exact_quote": "No customer accounts",
                        "char_start": 1,
                        "char_end": 10,
                    }
                ],
            }
        )

    with pytest.raises(ValueError, match="Expected 40 slots"):
        BenchManifest(
            slots=[
                BenchSlot(
                    slot_id="w_1",
                    domain="website",
                    split="dev",
                    status="awaiting_human_authoring_and_freeze",
                )
            ]
        )


def test_all_six_drafted_dev_threads_have_provenance_and_valid_offsets() -> None:
    """Every drafted dev fixture must pass code-point validation and AI-drafted marking."""
    dev_dir = REPO_ROOT / "eval" / "bench" / "dev"
    dev_files = sorted(dev_dir.glob("*.json"))
    assert len(dev_files) == 6
    for path in dev_files:
        thread = BenchThread.model_validate_json(path.read_text(encoding="utf-8"))
        assert thread.split == "dev"
        assert thread.label_provenance == "AI-drafted, needs human labels"
        assert thread.frozen is False


def test_metric_math_raw_counts_and_zero_denom_safety() -> None:
    """Verify exact raw counts and None rates (never fabricated) when denominators are 0."""
    empty_ratio = RatioMetric(0, 0)
    assert empty_ratio.rate is None
    assert "N/A (0 / 0)" in empty_ratio.format_display()

    f1_zero = F1Metric(tp=0, fp=0, fn=0)
    assert f1_zero.f1 is None
    assert "F1=N/A" in f1_zero.format_display()

    f1_real = F1Metric(tp=3, fp=1, fn=0)
    assert f1_real.precision == 0.75
    assert f1_real.recall == 1.0
    assert f1_real.f1 == 0.8571

    summary = aggregate_results(
        benchmark_name="FreelanceScopeBench",
        evaluated_split="dev",
        mode="replay",
        total_manifest_slots=40,
        dev_authored_count=6,
        test_frozen_count=0,
        results=[],
    )
    assert summary.threads_evaluated == 0
    assert summary.mean_questions_to_top_decision is None
    md = render_markdown_report(summary, [])
    assert "N/A (0 / 0)" in md


async def test_eval_runner_regenerates_report_with_real_nli(tmp_path: Path) -> None:
    """Verify single-command eval generates report.json and REPORT.md with real raw counts."""
    summary, results = await run_evaluation(
        llm_mode="replay",
        include_frozen_test=False,
        output_dir=tmp_path,
    )
    assert summary.threads_evaluated == 6
    assert summary.evaluated_split == "dev"
    assert summary.total_manifest_slots == 40
    assert summary.unsupported_promises == 0
    assert summary.hypothesis_leakage == 0
    assert summary.missed_impact_areas.numerator == 0
    assert len(results) == 6

    report_json = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report_json["summary"]["E1_grounding"]["unsupported_promises"] == 0
    report_md = (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    assert "AI-drafted, needs human labels" in report_md
    assert "Hard-Constraint Recall (HCR)" in report_md
