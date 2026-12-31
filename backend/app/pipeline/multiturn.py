"""Multi-turn reply reconciliation, contradiction detection, 8-area impact preview, and diffing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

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


def is_explicit_resolution_message(raw_text: str) -> bool:
    """Return True when a message explicitly instructs replacing an earlier rule."""
    return bool(_RESOLUTION_CUE_RE.search(raw_text))


def _claims_contradict(
    *,
    old_text: str,
    old_clause: str,
    old_is_exclusion: bool,
    old_dimension: str,
    new_res: VerificationResult,
    nli: NLIModelProtocol | None,
) -> str | None:
    """Return contradiction reason if new_res contradicts an earlier active fact/exclusion."""
    if new_res.evidence is None or new_res.status != "verified":
        return None
    if new_res.classification == "Missing":
        return None

    new_clause = new_res.evidence.full_clause
    new_is_exclusion = new_res.subtype == "Confirmed • Exclusion" or _is_negated(new_res.claim_text)

    old_stems = _content_stems(f"{old_text} {old_clause}")
    new_stems = _content_stems(f"{new_res.claim_text} {new_clause}")
    shared_stems = old_stems & new_stems

    # Must share a concrete domain concept (or at least 1 strong shared noun in same dimension)
    if not shared_stems:
        return None
    if old_dimension != new_res.dimension and len(shared_stems) < 2:
        return None

    # Opposite negation polarity on shared subject -> clear contradiction
    if old_is_exclusion != new_is_exclusion:
        return (
            f"Contradicts earlier rule ({old_clause!r}) with new rule ({new_clause!r}) "
            f"on {', '.join(sorted(shared_stems))}."
        )

    # Otherwise consult real NLI model on declarative client statements if available
    if nli is not None and nli.is_available:
        h_old = to_declarative_hypothesis(old_text, is_exclusion=old_is_exclusion)
        h_new = to_declarative_hypothesis(new_res.claim_text, is_exclusion=new_is_exclusion)
        pred = nli.predict(h_old, h_new)
        if pred.label == "contradiction" and pred.score >= 0.75:
            return (
                f"NLI-detected contradiction ({pred.score:.2f}) between "
                f"{old_clause!r} and {new_clause!r}."
            )

    return None


def find_contradictions(
    *,
    existing_claims: Sequence[dict[str, Any]],
    new_results: Sequence[VerificationResult],
    nli: NLIModelProtocol | None = None,
) -> list[DetectedContradiction]:
    """Compare new verified claims against earlier active claims and latest baseline facts."""
    detected: list[DetectedContradiction] = []
    for new_res in new_results:
        if new_res.status != "verified" or new_res.evidence is None:
            continue
        for old in existing_claims:
            old_ev_id = old.get("evidence_id")
            if not old_ev_id:
                continue
            reason = _claims_contradict(
                old_text=str(old["claim_text"]),
                old_clause=str(old["full_clause"]),
                old_is_exclusion=bool(old.get("is_exclusion", False)),
                old_dimension=str(old["dimension"]),
                new_res=new_res,
                nli=nli,
            )
            if reason is not None:
                detected.append(
                    DetectedContradiction(
                        old_claim_id=str(old["claim_id"]),
                        old_claim_text=str(old["claim_text"]),
                        old_evidence_id=str(old_ev_id),
                        old_quote=str(old["full_clause"]),
                        old_dimension=old["dimension"],
                        new_result=new_res,
                        reason=reason,
                    )
                )
                break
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
                "Verify external payment/provider refund API capabilities needed for "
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
