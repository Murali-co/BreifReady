"""E1-E6 raw metric structures and helpers for FreelanceScopeBench."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class RatioMetric:
    """Metric backed by exact integer numerator and denominator (None ratio if denom == 0)."""

    numerator: int
    denominator: int

    @property
    def rate(self) -> float | None:
        if self.denominator == 0:
            return None
        return round(self.numerator / self.denominator, 4)

    def format_display(self, *, as_percent: bool = True) -> str:
        if self.denominator == 0:
            return f"N/A ({self.numerator} / 0)"
        if as_percent:
            pct = (self.numerator / self.denominator) * 100.0
            return f"{self.numerator} / {self.denominator} ({pct:.1f}%)"
        return f"{self.numerator} / {self.denominator} ({self.numerator / self.denominator:.4f})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "numerator": self.numerator,
            "denominator": self.denominator,
            "rate": self.rate,
        }


@dataclass(frozen=True)
class F1Metric:
    """Precision, recall, and F1 backed by exact TP, FP, FN raw counts."""

    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float | None:
        denom = self.tp + self.fp
        return round(self.tp / denom, 4) if denom > 0 else None

    @property
    def recall(self) -> float | None:
        denom = self.tp + self.fn
        return round(self.tp / denom, 4) if denom > 0 else None

    @property
    def f1(self) -> float | None:
        denom = (2 * self.tp) + self.fp + self.fn
        return round((2 * self.tp) / denom, 4) if denom > 0 else None

    def format_display(self) -> str:
        f1_str = f"{self.f1:.4f}" if self.f1 is not None else "N/A"
        return f"F1={f1_str} (TP={self.tp}, FP={self.fp}, FN={self.fn})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": self.precision,
            "recall": self.recall,
            "f1": self.f1,
        }


@dataclass
class ThreadEvalResult:
    """Per-thread evaluation outcome with raw E1-E6 counts and telemetry."""

    thread_id: str
    domain: str
    split: str
    label_provenance: str
    turns_count: int
    hcr: RatioMetric
    claim_recall: RatioMetric
    false_pass_rate: RatioMetric
    span_accuracy: RatioMetric
    unsupported_promises: int
    contradiction_f1: F1Metric
    stale_claim_leakage: int
    top_decision_rank: int | None
    questions_generated: int
    missed_impact_areas: RatioMetric
    hypothesis_leakage: int
    latency_ms: float
    tokens: int

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["hcr"] = self.hcr.to_dict()
        data["claim_recall"] = self.claim_recall.to_dict()
        data["false_pass_rate"] = self.false_pass_rate.to_dict()
        data["span_accuracy"] = self.span_accuracy.to_dict()
        data["contradiction_f1"] = self.contradiction_f1.to_dict()
        data["missed_impact_areas"] = self.missed_impact_areas.to_dict()
        return data


@dataclass
class SuiteSummary:
    """Aggregated E1-E6 summary computed strictly from raw sums across evaluated threads."""

    benchmark_name: str
    evaluated_split: str
    mode: str
    threads_evaluated: int
    total_manifest_slots: int
    dev_authored_count: int
    test_frozen_count: int
    hcr: RatioMetric
    claim_recall: RatioMetric
    false_pass_rate: RatioMetric
    span_accuracy: RatioMetric
    unsupported_promises: int
    contradiction_f1: F1Metric
    stale_claim_leakage: int
    questions_to_top_decision_ranks: list[int] = field(default_factory=list)
    max_questions_observed: int = 0
    missed_impact_areas: RatioMetric = field(default_factory=lambda: RatioMetric(0, 0))
    hypothesis_leakage: int = 0
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0

    @property
    def mean_questions_to_top_decision(self) -> float | None:
        if not self.questions_to_top_decision_ranks:
            return None
        return round(
            sum(self.questions_to_top_decision_ranks) / len(self.questions_to_top_decision_ranks),
            3,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "benchmark_name": self.benchmark_name,
            "evaluated_split": self.evaluated_split,
            "mode": self.mode,
            "threads_evaluated": self.threads_evaluated,
            "total_manifest_slots": self.total_manifest_slots,
            "dev_authored_count": self.dev_authored_count,
            "test_frozen_count": self.test_frozen_count,
            "E1_grounding": {
                "hcr": self.hcr.to_dict(),
                "claim_recall": self.claim_recall.to_dict(),
                "false_pass_rate": self.false_pass_rate.to_dict(),
                "span_accuracy": self.span_accuracy.to_dict(),
                "unsupported_promises": self.unsupported_promises,
            },
            "E2_multiturn": {
                "contradiction_f1": self.contradiction_f1.to_dict(),
                "stale_claim_leakage": self.stale_claim_leakage,
            },
            "E3_questions": {
                "ranks": self.questions_to_top_decision_ranks,
                "mean_rank": self.mean_questions_to_top_decision,
                "max_questions_observed": self.max_questions_observed,
            },
            "E4_impact_preview": {
                "missed_impact_areas": self.missed_impact_areas.to_dict(),
            },
            "E5_telemetry": {
                "total_latency_ms": round(self.total_latency_ms, 2),
                "mean_latency_ms": round(
                    self.total_latency_ms / max(1, self.threads_evaluated), 2
                ),
                "total_tokens": self.total_tokens,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            },
            "E6_invariants": {
                "hypothesis_leakage": self.hypothesis_leakage,
            },
        }


def aggregate_results(
    *,
    benchmark_name: str,
    evaluated_split: str,
    mode: str,
    total_manifest_slots: int,
    dev_authored_count: int,
    test_frozen_count: int,
    results: list[ThreadEvalResult],
) -> SuiteSummary:
    """Aggregate raw integer numerators/denominators across all evaluated threads."""
    ranks = [r.top_decision_rank for r in results if r.top_decision_rank is not None]
    total_tokens = sum(r.tokens for r in results)
    # Gemini 2.5 Flash blended estimate (~$0.30/1M input + output weighted conservative estimate)
    # Always 0.0 when replay mode produces 0 tokens.
    est_cost = (total_tokens / 1_000_000.0) * 0.30 if mode == "live" and total_tokens > 0 else 0.0

    return SuiteSummary(
        benchmark_name=benchmark_name,
        evaluated_split=evaluated_split,
        mode=mode,
        threads_evaluated=len(results),
        total_manifest_slots=total_manifest_slots,
        dev_authored_count=dev_authored_count,
        test_frozen_count=test_frozen_count,
        hcr=RatioMetric(
            sum(r.hcr.numerator for r in results),
            sum(r.hcr.denominator for r in results),
        ),
        claim_recall=RatioMetric(
            sum(r.claim_recall.numerator for r in results),
            sum(r.claim_recall.denominator for r in results),
        ),
        false_pass_rate=RatioMetric(
            sum(r.false_pass_rate.numerator for r in results),
            sum(r.false_pass_rate.denominator for r in results),
        ),
        span_accuracy=RatioMetric(
            sum(r.span_accuracy.numerator for r in results),
            sum(r.span_accuracy.denominator for r in results),
        ),
        unsupported_promises=sum(r.unsupported_promises for r in results),
        contradiction_f1=F1Metric(
            tp=sum(r.contradiction_f1.tp for r in results),
            fp=sum(r.contradiction_f1.fp for r in results),
            fn=sum(r.contradiction_f1.fn for r in results),
        ),
        stale_claim_leakage=sum(r.stale_claim_leakage for r in results),
        questions_to_top_decision_ranks=ranks,
        max_questions_observed=max((r.questions_generated for r in results), default=0),
        missed_impact_areas=RatioMetric(
            sum(r.missed_impact_areas.numerator for r in results),
            sum(r.missed_impact_areas.denominator for r in results),
        ),
        hypothesis_leakage=sum(r.hypothesis_leakage for r in results),
        total_latency_ms=sum(r.latency_ms for r in results),
        total_tokens=total_tokens,
        estimated_cost_usd=est_cost,
    )
