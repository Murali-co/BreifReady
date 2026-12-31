"""End-to-end pipeline orchestrator: Normalizer -> Extractor -> Verifier -> Divergence -> Ranker."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from app.llm.client import CallBudget, LLMClient
from app.pipeline.divergence import (
    DecisionDivergence,
    DivergenceResult,
    generate_divergence,
)
from app.pipeline.extractor import extract_candidates
from app.pipeline.nli import NLIModelProtocol, get_nli_model
from app.pipeline.normalizer import NormalizedMessage
from app.pipeline.ranker import (
    ALL_SCENARIO_PAIRS,
    QuestionCandidate,
    RankingResult,
    rank_and_word_questions,
)
from app.pipeline.verifier import VerificationResult, verify_claims
from app.schemas.domain import Dimension


@dataclass(frozen=True)
class PipelineRunOutput:
    """Complete pipeline output for persistence in a single DB transaction."""

    verified_claims: tuple[VerificationResult, ...]
    blocked_suggestions: tuple[VerificationResult, ...]
    divergence: DivergenceResult
    ranking: RankingResult
    llm_calls: int
    tokens: int
    latency_seconds: float
    mode: str
    is_verified_live: bool


def _decision_question_template(
    decision: DecisionDivergence,
) -> tuple[str, tuple[str, ...]]:
    """Generate deterministic template question & bounded options from divergence scenarios."""
    options = tuple(sc.summary for sc in decision.scenarios[:3])
    if not options:
        options = ("Minimal scope", "Intermediate scope", "Comprehensive scope")
    label = decision.decision_key.replace("_", " ")
    return f"Which scope level applies for {label}?", options


def build_question_candidates(
    *,
    verified_claims: Sequence[VerificationResult],
    divergence: DivergenceResult,
    active_conflicts: Sequence[tuple[str, str, Dimension]] = (),
) -> list[QuestionCandidate]:
    """Assemble code-scored question candidates from conflicts, divergence, and open items."""
    candidates: list[QuestionCandidate] = []
    covered_dims: set[Dimension] = set()

    for idx, (conflict_key, prompt_text, dim) in enumerate(active_conflicts, start=1):
        candidates.append(
            QuestionCandidate(
                key=conflict_key or f"conflict_{idx}",
                decision_key=conflict_key or f"conflict_{idx}",
                dimension=dim,
                pairs=ALL_SCENARIO_PAIRS,
                template_text=prompt_text,
                template_options=("Keep latest client rule", "Keep earlier rule"),
                has_active_conflict=True,
            )
        )
        covered_dims.add(dim)

    for dec in divergence.decisions:
        if len(dec.scenarios) >= 3:
            pairs = ALL_SCENARIO_PAIRS
        elif len(dec.scenarios) == 2:
            pairs = ("A-B",)
        else:
            pairs = ("A-B",)
        text, opts = _decision_question_template(dec)
        candidates.append(
            QuestionCandidate(
                key=dec.decision_key,
                decision_key=dec.decision_key,
                dimension=dec.dimension,
                pairs=pairs,
                template_text=text,
                template_options=opts,
            )
        )
        covered_dims.add(dec.dimension)

    for claim in verified_claims:
        if claim.status != "verified" or claim.classification not in ("Unclear", "Missing"):
            continue
        if claim.dimension in covered_dims:
            continue
        covered_dims.add(claim.dimension)
        dim_label = claim.dimension.replace("_", " ")
        candidates.append(
            QuestionCandidate(
                key=f"clarify_{claim.dimension}",
                decision_key=f"clarify_{claim.dimension}",
                dimension=claim.dimension,
                pairs=("A-B", "A-C"),
                template_text=f"Please clarify {dim_label}: {claim.claim_text}?",
                template_options=("Confirm exact requirement", "Defer to next milestone"),
            )
        )

    return candidates


async def run_analysis_pipeline(
    *,
    messages: Sequence[NormalizedMessage],
    llm_client: LLMClient,
    nli: NLIModelProtocol | None = None,
    extraction_replay_key: str | None = None,
    divergence_replay_key: str | None = None,
    wording_replay_key: str | None = None,
    active_conflicts: Sequence[tuple[str, str, Dimension]] = (),
) -> PipelineRunOutput:
    """Run Extraction -> Verification -> Divergence -> Question Ranking within 4 LLM calls."""
    t0 = time.monotonic()
    budget = CallBudget()
    nli_model = nli if nli is not None else get_nli_model()

    extraction = await extract_candidates(
        messages=messages,
        llm_client=llm_client,
        budget=budget,
        replay_key=extraction_replay_key,
    )

    candidate_inputs = [item.candidate for item in extraction.items]
    verification = verify_claims(candidate_inputs, messages, nli=nli_model)

    divergence = await generate_divergence(
        verified_claims=verification.verified_claims,
        llm_client=llm_client,
        budget=budget,
        nli=nli_model,
        replay_key=divergence_replay_key,
    )

    question_candidates = build_question_candidates(
        verified_claims=verification.verified_claims,
        divergence=divergence,
        active_conflicts=active_conflicts,
    )
    ranking = await rank_and_word_questions(
        candidates=question_candidates,
        llm_client=llm_client,
        budget=budget,
        replay_key=wording_replay_key,
    )

    elapsed = round(time.monotonic() - t0, 4)
    return PipelineRunOutput(
        verified_claims=tuple(verification.verified_claims),
        blocked_suggestions=tuple(verification.blocked_suggestions),
        divergence=divergence,
        ranking=ranking,
        llm_calls=budget.calls_used,
        tokens=budget.total_tokens,
        latency_seconds=elapsed,
        mode=extraction.mode,
        is_verified_live=extraction.is_verified_live,
    )
