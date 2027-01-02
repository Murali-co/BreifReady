"""End-to-end pipeline orchestrator: Normalizer -> Extractor -> Verifier -> Divergence -> Ranker."""

from __future__ import annotations

import re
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
from app.pipeline.multiturn import find_unmapped_sentences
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
    template_fallbacks: tuple[str, ...] = ()


_STAFF_ADMIN_RE = re.compile(
    r"\b(?:staff|admin|manager|management|back-?office|dashboard|panel)\b",
    re.IGNORECASE,
)


_DATE_QUESTION_RE = re.compile(
    r"\b(?:soon|asap|quickly|next\s+week|this\s+week|tomorrow|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday|easter|christmas|exact\s+calendar\s+date|launch\s+date)\b",
    re.IGNORECASE,
)


def _conflict_options_from_text(prompt_text: str) -> tuple[str, str]:
    """Build client-friendly options naming the actual feature without internal jargon."""
    cleaned = prompt_text.removeprefix("Conflict:").strip()
    if " vs. " in cleaned:
        old_part, new_part = cleaned.split(" vs. ", 1)
        old_short = " ".join(old_part.strip().rstrip(".").split()[:7])
        new_short = " ".join(new_part.strip().rstrip(".").split()[:7])
        return (f"Yes, {new_short}", f"Keep as before: {old_short}")
    return ("Update to the new request", "Keep it as before")


def _decision_question_template(
    decision: DecisionDivergence,
) -> tuple[str, tuple[str, ...]]:
    """Generate plain-English template question & short options from divergence scenarios."""
    options = tuple(sc.summary for sc in decision.scenarios[:3])
    if not options:
        options = ("Basic setup", "Standard setup", "Full-featured setup")
    label = decision.decision_key.replace("_", " ")
    return f"What level of detail do you need for {label}?", options


def _build_client_context(verified_claims: Sequence[VerificationResult]) -> str:
    lines: list[str] = []
    for claim in verified_claims:
        if claim.status != "verified":
            continue
        label = claim.subtype or claim.classification or "Note"
        lines.append(f"- [{label}] ({claim.dimension}) {claim.claim_text}")
    return "\n".join(lines[:20])


def build_question_candidates(
    *,
    verified_claims: Sequence[VerificationResult],
    divergence: DivergenceResult,
    active_conflicts: Sequence[tuple[str, str, Dimension]] = (),
) -> list[QuestionCandidate]:
    """Assemble code-scored question candidates from conflicts, divergence, and open items."""
    candidates: list[QuestionCandidate] = []
    covered_dims: set[Dimension] = set()
    open_dims = {
        c.dimension
        for c in verified_claims
        if c.status == "verified" and c.classification in ("Unclear", "Missing")
    }
    confirmed_dims = {
        c.dimension
        for c in verified_claims
        if c.status == "verified" and c.classification == "Confirmed"
    }

    for idx, (conflict_key, prompt_text, dim) in enumerate(active_conflicts, start=1):
        candidates.append(
            QuestionCandidate(
                key=conflict_key or f"conflict_{idx}",
                decision_key=conflict_key or f"conflict_{idx}",
                dimension=dim,
                pairs=ALL_SCENARIO_PAIRS,
                template_text=prompt_text,
                template_options=_conflict_options_from_text(prompt_text),
                has_active_conflict=True,
            )
        )
        covered_dims.add(dim)

    for dec in divergence.decisions:
        if dec.dimension in confirmed_dims and dec.dimension not in open_dims:
            continue
        if dec.scenario_pairs:
            pairs = dec.scenario_pairs
        elif len(dec.scenarios) >= 3:
            pairs = ALL_SCENARIO_PAIRS
        else:
            pairs = ("A-B",)
        text, opts = _decision_question_template(dec)
        wants_date = dec.dimension == "timeline" or any(
            c.status == "verified"
            and c.dimension == dec.dimension
            and c.classification in ("Unclear", "Missing")
            and bool(_DATE_QUESTION_RE.search(f"{c.claim_text} {c.reason}"))
            for c in verified_claims
        )
        candidates.append(
            QuestionCandidate(
                key=dec.decision_key,
                decision_key=dec.decision_key,
                dimension=dec.dimension,
                pairs=pairs,
                template_text=text,
                template_options=opts,
                impact=dec.impact,
                risk=dec.risk,
                effort=dec.effort,
                input_type="date" if wants_date else "choice",
                live_question_text=dec.question_text,
                live_question_options=dec.question_options,
            )
        )
        covered_dims.add(dec.dimension)

    has_staff_or_admin = any(
        c.status == "verified" and bool(_STAFF_ADMIN_RE.search(c.claim_text))
        for c in verified_claims
    )
    if (
        has_staff_or_admin
        and "authentication_access" not in confirmed_dims
        and "authentication_access" not in covered_dims
    ):
        covered_dims.add("authentication_access")
        candidates.append(
            QuestionCandidate(
                key="staff_admin_access",
                decision_key="staff_admin_access",
                dimension="authentication_access",
                pairs=ALL_SCENARIO_PAIRS,
                template_text="Who needs to log in to view or manage staff and admin tools?",
                template_options=(
                    "Owner only with password",
                    "Separate logins per staff role",
                    "One shared staff login",
                ),
            )
        )

    for claim in verified_claims:
        if claim.status != "verified" or claim.classification not in ("Unclear", "Missing"):
            continue
        if claim.dimension in covered_dims:
            continue
        covered_dims.add(claim.dimension)
        dim_label = claim.dimension.replace("_", " ")
        wants_date = claim.dimension == "timeline" or bool(
            _DATE_QUESTION_RE.search(f"{claim.claim_text} {claim.reason}")
        )
        candidates.append(
            QuestionCandidate(
                key=f"clarify_{claim.dimension}",
                decision_key=f"clarify_{claim.dimension}",
                dimension=claim.dimension,
                pairs=("A-B", "A-C"),
                template_text=(
                    f"What exact calendar date should we plan for {claim.claim_text}?"
                    if wants_date
                    else f"Could you clarify your {dim_label} needs ({claim.claim_text})?"
                ),
                template_options=(
                    ("Within 2 weeks", "End of this month")
                    if wants_date
                    else ("Share exact details now", "Decide after first draft")
                ),
                input_type="date" if wants_date else "choice",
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
    unmapped = find_unmapped_sentences(messages, verification.verified_claims)
    all_verified_claims = [*verification.verified_claims, *unmapped]

    divergence = await generate_divergence(
        verified_claims=all_verified_claims,
        llm_client=llm_client,
        budget=budget,
        nli=nli_model,
        replay_key=divergence_replay_key,
    )

    question_candidates = build_question_candidates(
        verified_claims=all_verified_claims,
        divergence=divergence,
        active_conflicts=active_conflicts,
    )
    ranking = await rank_and_word_questions(
        candidates=question_candidates,
        llm_client=llm_client,
        budget=budget,
        replay_key=wording_replay_key,
        client_context=_build_client_context(all_verified_claims),
        divergence_is_live=divergence.is_verified_live,
    )

    fallbacks: list[str] = []
    if not nli_model.is_available:
        fallbacks.append("nli_unavailable")
    if divergence.decisions and not divergence.is_verified_live:
        fallbacks.append("divergence")
    elif divergence.decisions and any(
        d.ratings_source == "fallback" for d in divergence.decisions
    ):
        fallbacks.append("question_priority")
    if ranking.questions and not ranking.is_verified_live:
        fallbacks.append("question_wording")

    all_live = extraction.is_verified_live and len(fallbacks) == 0

    elapsed = round(time.monotonic() - t0, 4)
    return PipelineRunOutput(
        verified_claims=tuple(all_verified_claims),
        blocked_suggestions=tuple(verification.blocked_suggestions),
        divergence=divergence,
        ranking=ranking,
        llm_calls=budget.calls_used,
        tokens=budget.total_tokens,
        latency_seconds=elapsed,
        mode=extraction.mode,
        is_verified_live=all_live,
        template_fallbacks=tuple(fallbacks),
    )
