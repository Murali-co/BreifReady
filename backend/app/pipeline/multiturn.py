"""Multi-turn reply reconciliation, contradiction detection, 8-area impact preview, and diffing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.llm.client import CallBudget, LLMClient, LLMClientError
from app.pipeline.nli import NLIModelProtocol
from app.pipeline.normalizer import NormalizedMessage
from app.pipeline.verifier import (
    VerificationResult,
    _content_stems,
    _is_negated,
    to_declarative_hypothesis,
)
from app.schemas.domain import Dimension

IMPACT_AREAS: tuple[str, ...] = (
    "Frontend",
    "Backend",
    "Database",
    "Permissions/Security",
    "External Dependencies",
    "Testing",
    "Delivery Commitments",
    "Existing Project Scope",
)

_EXPLICIT_DATE_RE = re.compile(
    r"\b(?:\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}"
    r"|\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_RESOLUTION_CUE_RE = re.compile(
    r"\b(?:replace\s+(?:the\s+)?earlier\s+rule|supersede|override|ignore\s+(?:the\s+)?earlier|"
    r"instead\s+of\s+(?:the\s+)?earlier|new\s+rule|updated\s+rule)\b",
    re.IGNORECASE,
)

_NATURAL_RESOLUTION_RE = re.compile(
    r"\b(?:yes|yeah|yep|go\s+ahead|confirmed?|let['’]?s\s+(?:add|keep|do|include|enable|allow)|"
    r"please\s+(?:add|keep|include|enable|allow)|add\s+\w+|keep\s+(?:it|the\s+exclusion))\b",
    re.IGNORECASE,
)

_GENERIC_CONTEXT_STEMS: frozenset[str] = frozenset(
    {
        "able",
        "admin",
        "allow",
        "also",
        "buil",
        "build",
        "can",
        "clean",
        "client",
        "customer",
        "dashboard",
        "feature",
        "just",
        "let",
        "manager",
        "need",
        "now",
        "onlin",
        "online",
        "our",
        "page",
        "panel",
        "people",
        "pleas",
        "please",
        "run",
        "should",
        "simple",
        "site",
        "small",
        "staff",
        "system",
        "use",
        "user",
        "want",
        "websit",
        "website",
        "will",
    }
)


def _normalize_stem(word: str) -> str:
    w = word.lower().strip("'-")
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def _action_object_stems(text: str) -> set[str]:
    raw_stems = {_normalize_stem(s) for s in _content_stems(text)}
    return {s for s in raw_stems if len(s) >= 3 and s not in _GENERIC_CONTEXT_STEMS}


@dataclass(frozen=True)
class DetectedContradiction:
    """Pair of conflicting existing evidence and newly introduced claim/evidence."""

    old_claim_id: str
    old_claim_text: str
    old_evidence_id: str
    old_quote: str
    old_dimension: Dimension
    new_result: VerificationResult
    reason: str


@dataclass(frozen=True)
class ImpactAreaEntry:
    """Single area in the 8-area proposed-change impact preview."""

    area: str
    impact: str


def extract_explicit_dates(messages: Sequence[NormalizedMessage]) -> list[dict[str, str]]:
    """Detect explicit calendar dates across messages so they are flagged for review."""
    flagged: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for msg in messages:
        for match in _EXPLICIT_DATE_RE.finditer(msg.text):
            date_str = match.group(0)
            key = (msg.message_id, date_str.lower())
            if key in seen:
                continue
            seen.add(key)
            flagged.append(
                {
                    "message_id": msg.message_id,
                    "date": date_str,
                    "note": f"Explicit target date '{date_str}' flagged for feasibility review.",
                }
            )
    return flagged


def is_explicit_resolution_message(raw_text: str, *, has_open_conflicts: bool = False) -> bool:
    """Return True when a message resolves an earlier rule (explicitly or naturally)."""
    if _RESOLUTION_CUE_RE.search(raw_text):
        return True
    return bool(has_open_conflicts and _NATURAL_RESOLUTION_RE.search(raw_text))


def _score_contradiction(
    *,
    old_text: str,
    old_clause: str,
    old_is_exclusion: bool,
    old_dimension: str,
    new_res: VerificationResult,
    nli: NLIModelProtocol | None,
) -> tuple[float, str] | None:
    """Return (match_score, reason) if new_res contradicts an earlier active fact/exclusion."""
    if new_res.evidence is None or new_res.status != "verified":
        return None
    if new_res.classification == "Missing":
        return None

    new_clause = new_res.evidence.full_clause
    new_is_exclusion = new_res.subtype == "Confirmed • Exclusion" or _is_negated(new_res.claim_text)

    old_ao = _action_object_stems(f"{old_text} {old_clause}")
    new_ao = _action_object_stems(f"{new_res.claim_text} {new_clause}")
    shared_ao = old_ao & new_ao

    # Require same action+object overlap; NLI alone must never flag unrelated actions.
    if not shared_ao:
        return None
    if old_dimension != new_res.dimension and len(shared_ao) < 2:
        return None

    nli_contr_score = 0.0
    if nli is not None and nli.is_available:
        h_old = to_declarative_hypothesis(old_text, is_exclusion=old_is_exclusion)
        h_new = to_declarative_hypothesis(new_res.claim_text, is_exclusion=new_is_exclusion)
        pred = nli.predict(h_old, h_new)
        if pred.label == "contradiction":
            nli_contr_score = pred.score

    # Opposite negation polarity on shared action/object -> clear contradiction
    if old_is_exclusion != new_is_exclusion:
        score = (
            (1000.0 if old_is_exclusion else 0.0)
            + 100.0 * len(shared_ao)
            + (50.0 if old_dimension == new_res.dimension else 0.0)
            + 10.0 * nli_contr_score
        )
        reason = (
            f"Contradicts earlier rule ({old_clause!r}) with new rule ({new_clause!r}) "
            f"on {', '.join(sorted(shared_ao))}."
        )
        return score, reason

    # Same polarity requires strong NLI contradiction ON TOP of shared action+object (>= 2 stems)
    if len(shared_ao) >= 2 and nli_contr_score >= 0.85:
        score = (
            (1000.0 if old_is_exclusion else 0.0)
            + 100.0 * len(shared_ao)
            + (50.0 if old_dimension == new_res.dimension else 0.0)
            + 10.0 * nli_contr_score
        )
        reason = (
            f"NLI-detected contradiction ({nli_contr_score:.2f}) between "
            f"{old_clause!r} and {new_clause!r}."
        )
        return score, reason

    return None


def find_contradictions(
    *,
    existing_claims: Sequence[dict[str, Any]],
    new_results: Sequence[VerificationResult],
    nli: NLIModelProtocol | None = None,
) -> list[DetectedContradiction]:
    """Compare new verified claims against ALL earlier claims, checking exclusions first."""
    ordered_existing = sorted(
        existing_claims,
        key=lambda item: 0 if bool(item.get("is_exclusion", False)) else 1,
    )
    detected: list[DetectedContradiction] = []
    for new_res in new_results:
        if new_res.status != "verified" or new_res.evidence is None:
            continue
        best: tuple[float, DetectedContradiction] | None = None
        for old in ordered_existing:
            old_ev_id = old.get("evidence_id")
            if not old_ev_id:
                continue
            scored = _score_contradiction(
                old_text=str(old["claim_text"]),
                old_clause=str(old["full_clause"]),
                old_is_exclusion=bool(old.get("is_exclusion", False)),
                old_dimension=str(old["dimension"]),
                new_res=new_res,
                nli=nli,
            )
            if scored is None:
                continue
            match_score, reason = scored
            cand = DetectedContradiction(
                old_claim_id=str(old["claim_id"]),
                old_claim_text=str(old["claim_text"]),
                old_evidence_id=str(old_ev_id),
                old_quote=str(old["full_clause"]),
                old_dimension=old["dimension"],
                new_result=new_res,
                reason=reason,
            )
            if best is None or match_score > best[0]:
                best = (match_score, cand)
        if best is not None:
            detected.append(best[1])
    return detected


def build_eight_area_impact_preview(
    *,
    old_rule_text: str,
    new_rule_text: str,
    verified_facts: Sequence[str] = (),
    flagged_dates: Sequence[dict[str, str]] = (),
) -> list[dict[str, str]]:
    """Construct the SPEC Section 8 8-area impact preview anchored on verified facts."""
    date_note = (
        f" Review target date(s): {', '.join(d['date'] for d in flagged_dates)}."
        if flagged_dates
        else ""
    )
    facts_context = (
        f" Grounded against {len(verified_facts)} verified fact(s)."
        if verified_facts
        else ""
    )
    return [
        {
            "area": "Frontend",
            "impact": (
                f"Update UI controls from '{old_rule_text}' to support '{new_rule_text}'."
            ),
        },
        {
            "area": "Backend",
            "impact": f"Add/modify API endpoints and validation for '{new_rule_text}'.",
        },
        {
            "area": "Database",
            "impact": "Add/adjust persistent state and audit records for the updated rule.",
        },
        {
            "area": "Permissions/Security",
            "impact": f"Enforce role-based access rules implied by '{new_rule_text}'.",
        },
        {
            "area": "External Dependencies",
            "impact": (
                "Verify third-party integrations, APIs, or external services needed for "
                f"'{new_rule_text}'."
            ),
        },
        {
            "area": "Testing",
            "impact": "Add regression, role-authorization, and edge-case tests for the new rule.",
        },
        {
            "area": "Delivery Commitments",
            "impact": f"Re-assess delivery commitments before locking scope.{date_note}",
        },
        {
            "area": "Existing Project Scope",
            "impact": (
                f"Retires '{old_rule_text}' ONLY upon explicit human approval; "
                f"other verified rules remain intact.{facts_context}"
            ),
        },
    ]


class ImpactAreaLLMItem(BaseModel):
    """Structured impact description for one of the 8 project areas."""

    area: str = Field(min_length=1)
    impact: str = Field(min_length=1)


class EightAreaImpactOutput(BaseModel):
    """Structured 8-area scope change impact preview returned by Gemini."""

    areas: list[ImpactAreaLLMItem] = Field(default_factory=list)


async def generate_eight_area_impact_preview(
    *,
    old_rule_text: str,
    new_rule_text: str,
    verified_facts: Sequence[str] = (),
    flagged_dates: Sequence[dict[str, str]] = (),
    llm_client: LLMClient | None = None,
    budget: CallBudget | None = None,
) -> tuple[list[dict[str, str]], Literal["live", "replay", "template"]]:
    """Generate 8-area scope change impact via Gemini in live mode, or template fallback."""
    template_fallback = build_eight_area_impact_preview(
        old_rule_text=old_rule_text,
        new_rule_text=new_rule_text,
        verified_facts=verified_facts,
        flagged_dates=flagged_dates,
    )
    if llm_client is None or budget is None or budget.remaining <= 0:
        return template_fallback, "template"
    if llm_client._settings.llm_mode != "live":
        return template_fallback, "template"

    system_instruction = (
        "You are a senior software scoping analyst for BriefReady.\n"
        "Generate a concise, concrete 8-area impact preview for a proposed scope change.\n"
        f"You MUST cover all 8 areas: {', '.join(IMPACT_AREAS)}.\n"
        "Ground your analysis strictly in the provided verified project facts, old rule, "
        "new rule, and flagged dates. Do NOT invent unrelated features or prices."
    )
    facts_block = "\n".join(f"- {f}" for f in verified_facts) or "- (none)"
    dates_block = ", ".join(d.get("date", "") for d in flagged_dates if d.get("date")) or "none"
    user_content = (
        "<SCOPE_CHANGE_CONTEXT>\n"
        f"Replaced rule: {old_rule_text}\n"
        f"New rule: {new_rule_text}\n"
        f"Flagged dates: {dates_block}\n"
        f"Current verified facts:\n{facts_block}\n"
        "</SCOPE_CHANGE_CONTEXT>"
    )
    try:
        llm_res = await llm_client.generate_structured(
            stage="impact_preview",
            system_instruction=system_instruction,
            user_content=user_content,
            response_schema=EightAreaImpactOutput,
            budget=budget,
        )
    except LLMClientError:
        return template_fallback, "template"

    by_area = {
        item.area.strip().lower(): item.impact.strip()
        for item in llm_res.data.areas
        if item.area.strip() and item.impact.strip()
    }
    merged: list[dict[str, str]] = []
    used_template = False
    for tmpl in template_fallback:
        area_name = tmpl["area"]
        llm_impact = by_area.get(area_name.lower())
        if llm_impact:
            merged.append({"area": area_name, "impact": llm_impact})
        else:
            merged.append(tmpl)
            used_template = True
    return merged, ("template" if used_template else "live")


def compute_version_diff(
    snapshot_v1: dict[str, Any],
    snapshot_v2: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute (added_claims, removed_claims, changed_claims) between two baseline snapshots."""

    def _collect(snap: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
        collected: dict[tuple[str, str], dict[str, Any]] = {}
        for section in ("confirmed_brief", "to_be_confirmed"):
            for item in snap.get(section, []):
                key = (
                    str(item.get("dimension", "")),
                    str(item.get("claim_text", "")).strip().lower(),
                )
                collected[key] = item
        return collected

    map1 = _collect(snapshot_v1)
    map2 = _collect(snapshot_v2)

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []

    for key, item2 in map2.items():
        if key not in map1:
            added.append(item2)
        else:
            item1 = map1[key]
            if (
                item1.get("classification") != item2.get("classification")
                or item1.get("subtype") != item2.get("subtype")
            ):
                changed.append({"before": item1, "after": item2})

    for key, item1 in map1.items():
        if key not in map2:
            removed.append(item1)

    return added, removed, changed
