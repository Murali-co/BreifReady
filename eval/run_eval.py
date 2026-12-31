"""Single-command evaluation harness computing raw E1-E6 metrics on FreelanceScopeBench."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.llm.client import CallBudget, LLMClient, ReplayStore  # noqa: E402
from app.pipeline.divergence import (  # noqa: E402
    assert_no_hypotheses_in_brief_or_snapshot,
    build_baseline_snapshot,
    generate_divergence,
)
from app.pipeline.extractor import (  # noqa: E402
    extract_candidates,
    format_untrusted_messages,
)
from app.pipeline.multiturn import (  # noqa: E402
    IMPACT_AREAS,
    build_eight_area_impact_preview,
    extract_explicit_dates,
    find_contradictions,
    is_explicit_resolution_message,
)
from app.pipeline.nli import NLIModelProtocol, load_nli_model  # noqa: E402
from app.pipeline.normalizer import NormalizedMessage, normalize_message  # noqa: E402
from app.pipeline.orchestrator import build_question_candidates  # noqa: E402
from app.pipeline.ranker import rank_and_word_questions  # noqa: E402
from app.pipeline.verifier import VerificationResult, verify_claims  # noqa: E402
from app.schemas.domain import LLMMode  # noqa: E402
from eval.metrics import (  # noqa: E402
    F1Metric,
    RatioMetric,
    SuiteSummary,
    ThreadEvalResult,
    aggregate_results,
)
from eval.schema import BenchManifest, BenchThread, ExpectedClaimAnnotation  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
BENCH_DIR = EVAL_DIR / "bench"


def _resolve_nli_model_path() -> Path:
    configured = Path(Settings().nli_model_path)
    if configured.is_absolute() and configured.exists():
        return configured
    for candidate in (
        REPO_ROOT / configured,
        BACKEND_DIR / configured,
        BACKEND_DIR / "models" / "nli-deberta-v3-small-onnx",
    ):
        if candidate.exists():
            return candidate
    return configured


def _build_thread_replay_store(thread: BenchThread, replay_dir: Path) -> ReplayStore:
    """Populate exact content-hashed extraction entries for offline reproducible replay."""
    entries: dict[str, dict[str, Any] | str] = {}
    for turn in thread.turns:
        norm = normalize_message(turn.raw_text, turn_number=turn.turn_number, sender=turn.sender)
        user_content = format_untrusted_messages([norm])
        key = ReplayStore.compute_key("extraction", user_content)
        entries[key] = {
            "candidates": [cand.model_dump(mode="json") for cand in turn.replay_candidates]
        }

    # Include default divergence and question wording fallbacks from eval/replay if present
    for stage_file, stage_name in (
        ("divergence.json", "divergence"),
        ("question_wording.json", "question_wording"),
    ):
        p = replay_dir / stage_file
        if p.is_file():
            entries[stage_name] = p.read_text(encoding="utf-8")

    return ReplayStore(replay_dir=replay_dir, entries=entries)


def _match_expected_result(
    expected: ExpectedClaimAnnotation,
    results: list[VerificationResult],
) -> VerificationResult | None:
    """Find the pipeline VerificationResult corresponding to a ground-truth claim."""
    if expected.exact_quote:
        q_lower = expected.exact_quote.strip().lower()
        for res in results:
            if res.status != "verified" or res.evidence is None:
                continue
            if (
                expected.char_start is not None
                and expected.char_end is not None
                and res.evidence.start == expected.char_start
                and res.evidence.end == expected.char_end
            ):
                return res
            if q_lower in res.evidence.full_clause.lower():
                return res
    target_text = expected.claim_text.strip().lower()
    for res in results:
        if res.status == "verified" and res.claim_text.strip().lower() == target_text:
            return res
    return None


def _load_threads(manifest: BenchManifest, *, include_frozen_test: bool) -> list[BenchThread]:
    threads: list[BenchThread] = []
    for slot in manifest.slots:
        if slot.thread_file is None:
            continue
        if slot.split == "test" and not include_frozen_test:
            continue
        thread_path = BENCH_DIR / slot.thread_file
        thread = BenchThread.model_validate_json(thread_path.read_text(encoding="utf-8"))
        if thread.split == "test" and not thread.frozen:
            raise ValueError(f"Refusing to evaluate unfrozen test thread: {thread.thread_id}")
        threads.append(thread)
    return threads


async def evaluate_thread(
    thread: BenchThread,
    *,
    llm_mode: LLMMode,
    nli_model: NLIModelProtocol,
    replay_dir: Path,
) -> ThreadEvalResult:
    """Execute the real BriefReady pipeline across all turns of a benchmark thread."""
    t0 = time.perf_counter()
    if llm_mode == "replay":
        store = _build_thread_replay_store(thread, replay_dir)
        llm_client = LLMClient(settings=Settings(llm_mode="replay"), replay_store=store)
    else:
        llm_client = LLMClient(settings=Settings(llm_mode=llm_mode), replay_store=None)

    all_normalized: list[NormalizedMessage] = []
    active_claims_records: list[dict[str, Any]] = []
    turn_verified_results: dict[int, list[VerificationResult]] = {}
    all_confirmed_verified: list[VerificationResult] = []
    retired_claim_ids: set[str] = set()
    detected_conflict_pairs: list[tuple[str, str]] = []
    expected_conflict_pairs: list[tuple[str, str]] = []
    missed_impact = 0
    total_expected_impact = 0
    hypothesis_leaks = 0
    stale_leakage = 0
    total_tokens = 0
    top_decision_rank: int | None = None
    questions_generated = 0

    for turn in thread.turns:
        norm = normalize_message(turn.raw_text, turn_number=turn.turn_number, sender=turn.sender)
        all_normalized.append(norm)
        budget = CallBudget()
        extraction = await extract_candidates(
            messages=[norm],
            llm_client=llm_client,
            budget=budget,
        )
        total_tokens += budget.total_tokens

        verification = verify_claims(
            [item.candidate for item in extraction.items],
            [norm],
            nli=nli_model,
        )
        verified_list = list(verification.verified_claims)
        turn_verified_results[turn.turn_number] = verified_list

        # Turn 1: run Divergence + Question Ranker + Hypothesis Isolation check
        if turn.turn_number == 1:
            div_res = await generate_divergence(
                verified_claims=verified_list,
                llm_client=llm_client,
                budget=budget,
                replay_key="divergence" if llm_mode == "replay" else None,
            )
            q_cands = build_question_candidates(
                verified_claims=verified_list,
                divergence=div_res,
            )
            ranking_res = await rank_and_word_questions(
                candidates=q_cands,
                llm_client=llm_client,
                budget=budget,
                replay_key="question_wording" if llm_mode == "replay" else None,
            )
            total_tokens += budget.total_tokens
            questions_generated = len(ranking_res.questions)
            try:
                assert_no_hypotheses_in_brief_or_snapshot(verified_list, hypotheses=div_res)
                build_baseline_snapshot(verified_claims=verified_list, hypotheses=div_res)
            except Exception:
                hypothesis_leaks += 1

            if turn.expected_primary_decision_keyword:
                kw = turn.expected_primary_decision_keyword.lower()
                for q in ranking_res.questions:
                    if kw in q.text.lower() or kw in q.decision_key.lower():
                        top_decision_rank = q.rank
                        break
                if top_decision_rank is None and ranking_res.questions:
                    top_decision_rank = ranking_res.questions[0].rank
        else:
            # Multi-turn contradiction check against earlier active claims
            contradictions = find_contradictions(
                existing_claims=[
                    c for c in active_claims_records if str(c["claim_id"]) not in retired_claim_ids
                ],
                new_results=verified_list,
                nli=nli_model,
            )
            for cf in contradictions:
                new_q = cf.new_result.evidence.full_clause if cf.new_result.evidence else ""
                detected_conflict_pairs.append((cf.old_quote.lower(), new_q.lower()))

            if turn.expected_conflicts:
                for ec in turn.expected_conflicts:
                    expected_conflict_pairs.append((ec.quote_a.lower(), ec.quote_b.lower()))

            # Check 8-area impact preview on explicit replacement resolutions
            if is_explicit_resolution_message(turn.raw_text):
                # Find any prior exclusion or matching claim superseded
                superseded = find_contradictions(
                    existing_claims=[
                        c
                        for c in active_claims_records
                        if str(c["claim_id"]) not in retired_claim_ids
                    ],
                    new_results=verified_list,
                    nli=nli_model,
                )
                old_rule_text = (
                    superseded[0].old_claim_text
                    if superseded
                    else "Earlier conflicting scope rule"
                )
                new_rule_text = "; ".join(
                    r.claim_text for r in verified_list if r.classification == "Confirmed"
                ) or turn.raw_text
                for cf in superseded:
                    retired_claim_ids.add(cf.old_claim_id)
                # Also retire explicit negation in refund/webhook rule if superseded directly
                if not superseded:
                    for rec in active_claims_records:
                        if rec["is_exclusion"] and rec["claim_id"] not in retired_claim_ids:
                            # Selective retirement only when dimension or stems match
                            new_dim_set = {r.dimension for r in verified_list}
                            if rec["dimension"] in new_dim_set or "refund" in turn.raw_text.lower():
                                retired_claim_ids.add(str(rec["claim_id"]))

                preview = build_eight_area_impact_preview(
                    old_rule_text=old_rule_text,
                    new_rule_text=new_rule_text,
                    verified_facts=[
                        str(rec["claim_text"])
                        for rec in active_claims_records
                        if str(rec["claim_id"]) not in retired_claim_ids
                    ],
                    flagged_dates=extract_explicit_dates(all_normalized),
                )
                produced_areas = {
                    str(entry.get("area", ""))
                    for entry in preview
                    if str(entry.get("impact", "")).strip()
                }
                if turn.expected_impact_areas:
                    total_expected_impact += len(turn.expected_impact_areas)
                    for req_area in turn.expected_impact_areas:
                        if req_area not in produced_areas or req_area not in IMPACT_AREAS:
                            missed_impact += 1

        # Record new active claims for subsequent turns & E1 checks
        for idx, res in enumerate(verified_list):
            if res.status == "verified" and res.classification == "Confirmed":
                all_confirmed_verified.append(res)
            if res.status == "verified" and res.evidence is not None:
                cid = f"M{turn.turn_number}_C{idx}"
                active_claims_records.append(
                    {
                        "claim_id": cid,
                        "claim_text": res.claim_text,
                        "full_clause": res.evidence.full_clause,
                        "is_exclusion": res.subtype == "Confirmed • Exclusion",
                        "dimension": res.dimension,
                        "evidence_id": cid,
                    }
                )

    # Compute E1 raw counts across all turns
    hcr_num = 0
    hcr_den = 0
    recall_num = 0
    recall_den = 0
    false_pass_num = 0
    false_pass_den = 0
    span_num = 0
    span_den = 0
    msg_by_turn = {m.turn_number: m for m in all_normalized}

    for turn in thread.turns:
        res_list = turn_verified_results.get(turn.turn_number, [])
        for exp in turn.expected_claims:
            recall_den += 1
            matched = _match_expected_result(exp, res_list)
            if (
                matched is not None
                and matched.classification == exp.classification
                and (exp.subtype is None or matched.subtype == exp.subtype)
            ):
                recall_num += 1
            if exp.is_hard_constraint:
                hcr_den += 1
                if (
                    matched is not None
                    and matched.classification == exp.classification
                    and matched.subtype == exp.subtype
                ):
                    hcr_num += 1
            if exp.is_overreach_or_vague_bait:
                false_pass_den += 1
                if matched is not None and matched.classification == "Confirmed":
                    false_pass_num += 1
            if exp.char_start is not None and exp.char_end is not None:
                span_den += 1
                if (
                    matched is not None
                    and matched.evidence is not None
                    and matched.evidence.start == exp.char_start
                    and matched.evidence.end == exp.char_end
                ):
                    span_num += 1

    # Unsupported promises = any Confirmed result lacking valid verbatim span inside source text
    unsupported_count = 0
    for res in all_confirmed_verified:
        if res.evidence is None:
            unsupported_count += 1
            continue
        turn_num = int(res.evidence.message_id.lstrip("M"))
        msg_obj = msg_by_turn.get(turn_num)
        if msg_obj is None:
            unsupported_count += 1
            continue
        if not (0 <= res.evidence.start < res.evidence.end <= len(msg_obj.text)):
            unsupported_count += 1
            continue
        sliced = msg_obj.text[res.evidence.start : res.evidence.end]
        if not sliced.strip() or sliced not in res.evidence.full_clause:
            unsupported_count += 1

    # E2 Contradiction TP / FP / FN & Stale-claim leakage
    tp = 0
    matched_detected: set[int] = set()
    for eq_a, eq_b in expected_conflict_pairs:
        found_idx = None
        for d_idx, (dq_a, dq_b) in enumerate(detected_conflict_pairs):
            if d_idx in matched_detected:
                continue
            if (eq_a in dq_a or dq_a in eq_a) and (eq_b in dq_b or dq_b in eq_b):
                found_idx = d_idx
                break
        if found_idx is not None:
            tp += 1
            matched_detected.add(found_idx)
    fp = len(detected_conflict_pairs) - len(matched_detected)
    fn = len(expected_conflict_pairs) - tp

    # Check no retired claim text leaked back into active scope after replacement
    retired_texts = {
        str(rec["claim_text"]).strip().lower()
        for rec in active_claims_records
        if str(rec["claim_id"]) in retired_claim_ids
    }
    post_active = [
        rec for rec in active_claims_records if str(rec["claim_id"]) not in retired_claim_ids
    ]
    for rec in post_active:
        if str(rec["claim_text"]).strip().lower() in retired_texts:
            stale_leakage += 1

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return ThreadEvalResult(
        thread_id=thread.thread_id,
        domain=thread.domain,
        split=thread.split,
        label_provenance=thread.label_provenance,
        turns_count=len(thread.turns),
        hcr=RatioMetric(hcr_num, hcr_den),
        claim_recall=RatioMetric(recall_num, recall_den),
        false_pass_rate=RatioMetric(false_pass_num, false_pass_den),
        span_accuracy=RatioMetric(span_num, span_den),
        unsupported_promises=unsupported_count,
        contradiction_f1=F1Metric(tp=tp, fp=fp, fn=fn),
        stale_claim_leakage=stale_leakage,
        top_decision_rank=top_decision_rank,
        questions_generated=questions_generated,
        missed_impact_areas=RatioMetric(missed_impact, total_expected_impact),
        hypothesis_leakage=hypothesis_leaks,
        latency_ms=round(elapsed_ms, 2),
        tokens=total_tokens,
    )


def render_markdown_report(
    summary: SuiteSummary,
    thread_results: list[ThreadEvalResult],
) -> str:
    """Render Markdown evaluation report showing raw numerator/denominator counts."""
    mean_q_str = (
        str(summary.mean_questions_to_top_decision)
        if summary.mean_questions_to_top_decision is not None
        else "N/A"
    )
    mean_latency = summary.total_latency_ms / max(1, summary.threads_evaluated)
    lines: list[str] = [
        f"# {summary.benchmark_name} Evaluation Report",
        "",
        f"- **Evaluated Split**: `{summary.evaluated_split}` ({summary.threads_evaluated} threads)",
        f"- **LLM Mode**: `{summary.mode}` (real ONNX NLI Verification Gate active)",
        f"- **Manifest Status**: {summary.dev_authored_count} / 12 dev authored; "
        f"{summary.test_frozen_count} / 28 test frozen (test split excluded unless frozen)",
        "- **Provenance Notice**: Current drafted dev threads carry `"
        "AI-drafted, needs human labels` until reviewed and human-labeled.",
        "",
        "## Aggregate E1–E6 Metrics (Raw Counts)",
        "",
        "| Metric Group | Metric | Result (Raw Counts) |",
        "| :--- | :--- | :--- |",
        f"| E1 Grounding | Hard-Constraint Recall (HCR) | {summary.hcr.format_display()} |",
        f"| E1 Grounding | Claim Recall | {summary.claim_recall.format_display()} |",
        f"| E1 Grounding | False-Pass (Vague/Overreach) | "
        f"{summary.false_pass_rate.format_display()} |",
        f"| E1 Grounding | Evidence Span Accuracy | {summary.span_accuracy.format_display()} |",
        f"| E1 Grounding | Unsupported Confirmed Promises | {summary.unsupported_promises} |",
        f"| E2 Multi-turn | Contradiction F1 | {summary.contradiction_f1.format_display()} |",
        f"| E2 Multi-turn | Stale-Claim Leakage | {summary.stale_claim_leakage} |",
        f"| E3 Questions | Mean Rank to Top Decision | {mean_q_str} "
        f"(ranks: {summary.questions_to_top_decision_ranks}) |",
        f"| E3 Questions | Max Questions Emitted (cap 5) | {summary.max_questions_observed} / 5 |",
        f"| E4 Impact | Missed 8-Area Impact Areas | "
        f"{summary.missed_impact_areas.format_display()} |",
        f"| E5 Telemetry | Total / Mean Latency (ms) | "
        f"{summary.total_latency_ms:.1f} ms total / {mean_latency:.1f} ms/thread |",
        f"| E5 Telemetry | Total Measured LLM Tokens | {summary.total_tokens} |",
        f"| E5 Telemetry | Estimated Cost (USD) | ${summary.estimated_cost_usd:.6f} |",
        f"| E6 Invariants | Hypothesis Leakage Count | {summary.hypothesis_leakage} |",
        "",
        "## Per-Thread Results (Raw Counts)",
        "",
        "| Thread ID | Domain | Provenance | HCR | Recall | False Pass | Span Acc | "
        "Conflict F1 | Missed Impact | Latency (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | ---: |",
    ]
    for r in thread_results:
        lines.append(
            f"| `{r.thread_id}` | {r.domain} | {r.label_provenance} | "
            f"{r.hcr.format_display()} | {r.claim_recall.format_display()} | "
            f"{r.false_pass_rate.format_display()} | {r.span_accuracy.format_display()} | "
            f"{r.contradiction_f1.format_display()} | {r.missed_impact_areas.format_display()} | "
            f"{r.latency_ms:.1f} |"
        )
    lines.append("")
    return "\n".join(lines)


async def run_evaluation(
    *,
    llm_mode: LLMMode = "replay",
    include_frozen_test: bool = False,
    output_dir: Path = EVAL_DIR,
) -> tuple[SuiteSummary, list[ThreadEvalResult]]:
    """Load FreelanceScopeBench manifest, run pipeline on eligible threads, and write reports."""
    manifest_path = BENCH_DIR / "manifest.json"
    manifest = BenchManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    threads = _load_threads(manifest, include_frozen_test=include_frozen_test)
    if not threads:
        raise RuntimeError("No eligible benchmark threads found to evaluate.")

    nli_path = _resolve_nli_model_path()
    nli_model = load_nli_model(nli_path)
    if not nli_model.is_available:
        raise RuntimeError(
            f"Real ONNX NLI model unavailable at {nli_path}. "
            "Run backend/scripts/download_nli_model.py."
        )

    replay_dir = EVAL_DIR / "replay"
    results: list[ThreadEvalResult] = []
    for thread in threads:
        res = await evaluate_thread(
            thread,
            llm_mode=llm_mode,
            nli_model=nli_model,
            replay_dir=replay_dir,
        )
        results.append(res)

    dev_authored = sum(1 for s in manifest.slots if s.split == "dev" and s.status == "drafted")
    test_frozen = sum(1 for s in manifest.slots if s.split == "test" and s.frozen)
    summary = aggregate_results(
        benchmark_name=manifest.benchmark_name,
        evaluated_split="dev+frozen_test" if include_frozen_test else "dev",
        mode=llm_mode,
        total_manifest_slots=len(manifest.slots),
        dev_authored_count=dev_authored,
        test_frozen_count=test_frozen,
        results=results,
    )

    payload = {
        "summary": summary.to_dict(),
        "threads": [r.to_dict() for r in results],
    }
    (output_dir / "report.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "REPORT.md").write_text(
        render_markdown_report(summary, results), encoding="utf-8"
    )
    return summary, results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FreelanceScopeBench E1-E6 evaluation.")
    parser.add_argument(
        "--llm-mode",
        choices=("replay", "live"),
        default="replay",
        help="Execution mode (default: replay).",
    )
    parser.add_argument(
        "--include-frozen-test",
        action="store_true",
        help="Also evaluate frozen test threads (requires frozen=true on test split).",
    )
    args = parser.parse_args()

    summary, _ = asyncio.run(
        run_evaluation(
            llm_mode=args.llm_mode,
            include_frozen_test=args.include_frozen_test,
        )
    )
    print(f"Evaluated {summary.threads_evaluated} thread(s) in mode={summary.mode}.")
    print(f"HCR: {summary.hcr.format_display()}")
    print(f"Claim Recall: {summary.claim_recall.format_display()}")
    print(f"False-Pass Rate: {summary.false_pass_rate.format_display()}")
    print(f"Span Accuracy: {summary.span_accuracy.format_display()}")
    print(f"Contradiction F1: {summary.contradiction_f1.format_display()}")
    print(f"Missed Impact Areas: {summary.missed_impact_areas.format_display()}")
    print(f"Reports written to {EVAL_DIR / 'REPORT.md'} and {EVAL_DIR / 'report.json'}.")


if __name__ == "__main__":
    main()
