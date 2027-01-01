"""Multi-turn reply reconciliation, contradiction detection, 8-area impact preview, and diffing."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.llm.client import CallBudget, LLMClient, LLMClientError
from app.pipeline.nli import NLIModelProtocol
from app.pipeline.normalizer import NormalizedMessage, ResolvedEvidenceSpan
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

_KEEP_ORIGINAL_RE = re.compile(
    r"\b(?:keep\s+(?:it\s+)?as\s+before|keep\s+(?:the\s+)?original|stick\s+to\s+(?:the\s+)?original|"
    r"no,\s*keep\s+it|don['’]?t\s+add\s+it|leave\s+it\s+as\s+before|keep\s+it\s+off)\b",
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


def is_keep_original_reply(raw_text: str, *, has_open_conflicts: bool = False) -> bool:
    """Return True when a reply asks to keep the original rule and drop the conflict."""
    if not has_open_conflicts:
        return False
    return bool(_KEEP_ORIGINAL_RE.search(raw_text))


def is_explicit_resolution_message(raw_text: str, *, has_open_conflicts: bool = False) -> bool:
    """Return True when a message resolves an earlier rule (explicitly or naturally)."""
    if is_keep_original_reply(raw_text, has_open_conflicts=has_open_conflicts):
        return False
    if _RESOLUTION_CUE_RE.search(raw_text):
        return True
    return bool(has_open_conflicts and _NATURAL_RESOLUTION_RE.search(raw_text))


def _fuzzy_shared_stems(old_ao: set[str], new_ao: set[str]) -> set[str]:
    """Return shared stems allowing minor client typos (e.g. 'odering' <-> 'order')."""
    shared = set(old_ao & new_ao)
    for a in old_ao:
        if len(a) < 4:
            continue
        for b in new_ao:
            if len(b) < 4 or abs(len(a) - len(b)) > 2:
                continue
            if a == b:
                continue
            if difflib.SequenceMatcher(None, a, b).ratio() >= 0.78:
                shared.add(f"{a}~{b}")
    return shared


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
    shared_ao = _fuzzy_shared_stems(old_ao, new_ao)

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
    best_by_old_id: dict[str, tuple[float, DetectedContradiction]] = {}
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
            oid = best[1].old_claim_id
            prev = best_by_old_id.get(oid)
            if prev is None or best[0] > prev[0]:
                best_by_old_id[oid] = best
    return [entry[1] for entry in best_by_old_id.values()]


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


class GeminiConflictItem(BaseModel):
    """One suspected contradiction identified by the independent Gemini conflict check."""

    old_claim_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    reply_quote: str = Field(min_length=1)


class GeminiConflictCheckOutput(BaseModel):
    """Structured output for the independent Gemini conflict check."""

    conflicts: list[GeminiConflictItem] = Field(default_factory=list)
    uncertain: bool = Field(default=False)
    uncertain_reason: str | None = Field(default=None)


async def detect_conflicts_with_gemini(
    *,
    existing_claims: Sequence[dict[str, Any]],
    new_message: NormalizedMessage,
    new_results: Sequence[VerificationResult],
    llm_client: LLMClient | None,
    budget: CallBudget | None,
    status_out: dict[str, Any] | None = None,
) -> list[DetectedContradiction]:
    """Independent Gemini conflict check comparing a new client reply against all earlier rules."""
    if not existing_claims or llm_client is None or budget is None or budget.remaining <= 0:
        return []
    if llm_client._settings.llm_mode != "live":
        return []

    by_id = {str(c["claim_id"]): c for c in existing_claims if c.get("evidence_id")}
    if not by_id:
        return []

    rules_lines = [
        f"- id={cid} | exclusion={bool(c.get('is_exclusion'))} | "
        f"dim={c.get('dimension')} | rule={c.get('claim_text')!r}"
        for cid, c in by_id.items()
    ]
    system_instruction = (
        "You are an independent contradiction detector for BriefReady.\n"
        "Compare <NEW_CLIENT_REPLY> against every rule in <EXISTING_RULES>.\n"
        "Rules:\n"
        "1. Flag a conflict ONLY when the reply reverses, contradicts, or replaces an "
        "earlier rule (e.g. 'No X' rules vs 'Do X', or conflicting dates/limits).\n"
        "2. Do NOT flag unrelated features (e.g. 'book a table' vs 'order food') or mere "
        "refinements/details (e.g. 'Use Stripe Checkout' for 'hosted checkout').\n"
        "3. Return at most one conflict per old_claim_id using its exact id."
    )
    user_content = (
        "<EXISTING_RULES>\n"
        + "\n".join(rules_lines)
        + "\n</EXISTING_RULES>\n<NEW_CLIENT_REPLY>\n"
        + new_message.text
        + "\n</NEW_CLIENT_REPLY>"
    )
    llm_res = await llm_client.generate_structured(
        stage="conflict_check",
        system_instruction=system_instruction,
        user_content=user_content,
        response_schema=GeminiConflictCheckOutput,
        budget=budget,
    )
    if status_out is not None:
        status_out["uncertain"] = bool(llm_res.data.uncertain)
        status_out["uncertain_reason"] = llm_res.data.uncertain_reason

    verified_new = [r for r in new_results if r.status == "verified" and r.evidence is not None]
    detected: list[DetectedContradiction] = []
    seen_old_ids: set[str] = set()
    for item in llm_res.data.conflicts:
        cid = item.old_claim_id.strip()
        old = by_id.get(cid)
        if old is None or cid in seen_old_ids:
            continue
        seen_old_ids.add(cid)

        # Anchor to the best matching verified new claim, or the reply sentence span
        matched_new = next(
            (
                r
                for r in verified_new
                if r.evidence is not None
                and (
                    item.reply_quote.lower() in r.evidence.full_clause.lower()
                    or r.claim_text.lower() in item.reply_quote.lower()
                )
            ),
            verified_new[0] if verified_new else None,
        )
        if matched_new is None:
            sent = new_message.sentences[0] if new_message.sentences else None
            start = sent.start if sent else 0
            end = sent.end if sent else new_message.char_length
            clause = sent.text if sent else new_message.text
            sent_id = sent.global_id if sent else f"{new_message.message_id}.S1"
            matched_new = VerificationResult(
                claim_text=item.reply_quote.strip(),
                dimension=old["dimension"],
                classification="Confirmed",
                subtype=None,
                status="verified",
                reason="Verified reply span for Gemini-detected conflict.",
                evidence=ResolvedEvidenceSpan(
                    message_id=new_message.message_id,
                    sentence_id=sent_id,
                    start=start,
                    end=end,
                    full_clause=clause,
                ),
            )
        detected.append(
            DetectedContradiction(
                old_claim_id=cid,
                old_claim_text=str(old["claim_text"]),
                old_evidence_id=str(old["evidence_id"]),
                old_quote=str(old["full_clause"]),
                old_dimension=old["dimension"],
                new_result=matched_new,
                reason=f"Gemini conflict check: {item.reason.strip()}",
            )
        )
    return detected


def merge_contradictions(
    local: Sequence[DetectedContradiction],
    gemini: Sequence[DetectedContradiction],
) -> list[DetectedContradiction]:
    """Union local NLI+rule and Gemini contradictions, deduplicated by old_claim_id."""
    merged: dict[str, DetectedContradiction] = {}
    for item in local:
        merged[item.old_claim_id] = item
    for item in gemini:
        if item.old_claim_id not in merged:
            merged[item.old_claim_id] = item
    return list(merged.values())


_TRIVIAL_GREETING_RE = re.compile(
    r"^\s*(?:hi|hello|hey|thanks|thank\s+you|ok|okay|sure|great|sounds\s+good)[!.,\s]*$",
    re.IGNORECASE,
)


def find_unmapped_sentences(
    messages: Sequence[NormalizedMessage],
    verified_claims: Sequence[VerificationResult],
) -> list[VerificationResult]:
    """Flag any non-trivial client sentence that produced no verified claim."""
    covered: set[tuple[str, int, int]] = set()
    for claim in verified_claims:
        if claim.status == "verified" and claim.evidence is not None:
            covered.add((claim.evidence.message_id, claim.evidence.start, claim.evidence.end))

    flagged: list[VerificationResult] = []
    for msg in messages:
        if msg.sender != "client":
            continue
        for sent in msg.sentences:
            if _TRIVIAL_GREETING_RE.match(sent.text):
                continue
            has_overlap = any(
                mid == msg.message_id and not (ev_end <= sent.start or ev_start >= sent.end)
                for (mid, ev_start, ev_end) in covered
            )
            if not has_overlap:
                flagged.append(
                    VerificationResult(
                        claim_text=f"Unmapped client statement (needs review): {sent.text}",
                        dimension="goals_product",
                        classification="Unclear",
                        subtype=None,
                        status="verified",
                        reason=(
                            "Client sentence produced no verified claim; flagged for manual review "
                            "so nothing is silently dropped."
                        ),
                        evidence=ResolvedEvidenceSpan(
                            message_id=msg.message_id,
                            sentence_id=sent.global_id,
                            start=sent.start,
                            end=sent.end,
                            full_clause=sent.text,
                        ),
                    )
                )
    return flagged
