"""Verification Gate (SPEC Section 5): Provenance -> Rules -> NLI -> Audit."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.pipeline.extractor import ExtractedCandidate, OwnerRole
from app.pipeline.nli import (
    NLILabel,
    NLIModelProtocol,
    NLIThresholds,
    get_nli_model,
)
from app.pipeline.normalizer import (
    NormalizedMessage,
    ResolvedEvidenceSpan,
    resolve_quote_offsets,
)
from app.schemas.domain import ClaimClassification, ClaimSubtype, Dimension

DEFAULT_VAGUE_TERMS: frozenset[str] = frozenset(
    {
        "asap",
        "attractive",
        "basic",
        "clean",
        "easy",
        "efficient",
        "eventually",
        "fast",
        "flexible",
        "good",
        "great",
        "intuitive",
        "lightweight",
        "minimalist",
        "modern",
        "nice",
        "polished",
        "professional",
        "quick",
        "quickly",
        "robust",
        "scalable",
        "seamless",
        "shortly",
        "simple",
        "sleek",
        "soon",
        "standard",
        "tbd",
        "user-friendly",
        "whenever",
    }
)

_RELATIVE_DATE_RE = re.compile(
    r"\b(?:"
    r"today|tomorrow|tonight|yesterday"
    r"|this\s+(?:week|weekend|month|quarter|year)"
    r"|next\s+(?:week|weekend|month|quarter|year)"
    r"|end\s+of\s+(?:the\s+)?(?:week|month|quarter|year)"
    r"|(?:by\s+|before\s+|on\s+|next\s+|this\s+)?(?:"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|easter|christmas|thanksgiving|diwali|new\s+year"
    r")"
    r"|q[1-4]"
    r")\b",
    re.IGNORECASE,
)
_EXPLICIT_DATE_RE = re.compile(
    r"\b(?:\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b"
)

_NEGATION_UNIT_RE = re.compile(
    r"\b(?:"
    r"neither\b[^.?!;]*?\bnor"
    r"|no"
    r"|not"
    r"|never"
    r"|without"
    r"|none"
    r"|nor"
    r"|don['’]t"
    r"|doesn['’]t"
    r"|didn['’]t"
    r"|won['’]t"
    r"|wouldn['’]t"
    r"|can['’]t"
    r"|cannot"
    r"|couldn['’]t"
    r"|shouldn['’]t"
    r"|isn['’]t"
    r"|aren['’]t"
    r"|wasn['’]t"
    r"|weren['’]t"
    r"|exclude|excludes|excluded|excluding"
    r"|disallow|disallows|disallowed"
    r"|forbid|forbids|forbidden"
    r"|prohibit|prohibits|prohibited"
    r"|ban|bans|banned"
    r"|omit|omits|omitted"
    r"|skip|skips|skipped"
    r")\b",
    re.IGNORECASE,
)

_NEGATIVE_PREFIX_RE = re.compile(
    r"^(?:un|in|im|dis)(?:able|allowed|supported|available|wanted|needed)\b",
    re.IGNORECASE,
)

_CLIENT_DUTY_CLAUSE_RE = re.compile(
    r"\b(?:"
    r"we['’]ll|we\s+will|we\s+are\s+going\s+to|we\s+plan\s+to|we\s+can\s+(?:send|provide|supply|upload|share|write|shoot)"
    r"|we\s+(?:send|provide|supply|upload|share|handle)"
    r"|our\s+team\s+(?:will|['’]ll|can)\s+(?:send|provide|supply|upload|share|write|shoot|handle)"
    r"|client\s+(?:will|to|sends|provides|supplies)"
    r")\b",
    re.IGNORECASE,
)

_BUILDER_FRAMING_RE = re.compile(
    r"\b(?:builder|developer|freelancer|agency|engineer|we\s+build)\b",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9]+(?:[-'’][a-z0-9]+)*", re.IGNORECASE)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "client",
        "do",
        "does",
        "for",
        "from",
        "have",
        "how",
        "in",
        "into",
        "is",
        "it",
        "its",
        "must",
        "need",
        "needs",
        "no",
        "not",
        "of",
        "on",
        "only",
        "or",
        "our",
        "requested",
        "require",
        "required",
        "should",
        "that",
        "the",
        "their",
        "them",
        "they",
        "this",
        "to",
        "use",
        "want",
        "wants",
        "we",
        "we'll",
        "we’ll",
        "will",
        "with",
        "without",
    }
)

_GENERIC_PLACEHOLDER_WORDS: frozenset[str] = frozenset(
    {
        "app",
        "application",
        "apps",
        "business",
        "businesses",
        "company",
        "companies",
        "i",
        "me",
        "my",
        "platform",
        "portal",
        "product",
        "project",
        "service",
        "site",
        "software",
        "solution",
        "something",
        "startup",
        "system",
        "thing",
        "tool",
        "us",
        "web",
        "website",
        "websites",
        "work",
        "you",
        "your",
    }
)


@dataclass(frozen=True)
class VerifierConfig:
    """Configurable rules and NLI thresholds for the verification gate."""

    vague_terms: frozenset[str] = field(default_factory=lambda: DEFAULT_VAGUE_TERMS)
    nli_thresholds: NLIThresholds = field(default_factory=NLIThresholds)
    min_grounding_overlap_ratio: float = 0.5


class ClaimInput(BaseModel):
    """Input claim accepted by verify_claim."""

    claim_text: str = Field(min_length=1)
    quote: str | None = None
    sentence_id: str | None = None
    occurrence: int = Field(default=1, ge=1)
    proposed_classification: ClaimClassification = "Confirmed"
    proposed_subtype: ClaimSubtype | None = None
    dimension: Dimension = "goals_product"
    owner: OwnerRole = "unspecified"


class VerificationResult(BaseModel):
    """Outcome of verifying a single claim through Provenance -> Rules -> NLI."""

    claim_text: str
    dimension: Dimension
    classification: ClaimClassification | None
    subtype: ClaimSubtype | None = None
    status: Literal["verified", "rejected"]
    reason: str
    evidence: ResolvedEvidenceSpan | None = None
    nli_score: float | None = None
    nli_label: NLILabel | None = None
    hypothesis: str | None = None
    derived_claims: list[VerificationResult] = Field(default_factory=list)


class VerificationBatchResult(BaseModel):
    """Aggregated verified claims and rejected/blocked suggestions for a run."""

    verified_claims: list[VerificationResult] = Field(default_factory=list)
    blocked_suggestions: list[VerificationResult] = Field(default_factory=list)


def _coerce_claim(claim: ClaimInput | ExtractedCandidate | dict[str, Any]) -> ClaimInput:
    if isinstance(claim, ClaimInput):
        return claim
    if isinstance(claim, ExtractedCandidate):
        return ClaimInput(
            claim_text=claim.claim_text,
            quote=claim.quote,
            sentence_id=claim.sentence_id,
            occurrence=claim.occurrence,
            proposed_classification=claim.proposed_classification,
            dimension=claim.dimension,
            owner=claim.owner,
        )
    return ClaimInput.model_validate(claim)


def _count_negations(text: str) -> int:
    """Count negation markers, treating double negatives as canceling out."""
    count = len(_NEGATION_UNIT_RE.findall(text))
    for word in _WORD_RE.findall(text):
        if _NEGATIVE_PREFIX_RE.match(word):
            count += 1
    return count


def _is_negated(text: str) -> bool:
    """Return True when text contains an odd number of negation cues."""
    return _count_negations(text) % 2 == 1


def _extract_vague_hits(text: str, vague_terms: frozenset[str]) -> list[str]:
    """Return sorted unique vague terms present in the given text slice."""
    lower = text.lower()
    hits: set[str] = set()
    for term in vague_terms:
        if "-" in term:
            if re.search(rf"\b{re.escape(term)}\b", lower):
                hits.add(term)
        elif re.search(rf"\b{re.escape(term)}\b", lower):
            hits.add(term)
    return sorted(hits)


def _stem_token(token: str) -> str:
    lower = token.lower().strip("’'")
    if len(lower) > 4 and lower.endswith("ies"):
        return lower[:-3] + "y"
    if len(lower) > 4 and lower.endswith("ing"):
        return lower[:-3]
    if len(lower) > 3 and lower.endswith("ed"):
        return lower[:-2]
    if len(lower) > 3 and lower.endswith("s") and not lower.endswith("ss"):
        return lower[:-1]
    return lower


def _content_stems(text: str) -> set[str]:
    tokens = _WORD_RE.findall(text.lower())
    return {_stem_token(tok) for tok in tokens if tok.lower() not in _STOPWORDS and len(tok) > 1}


_IMPERATIVE_VERBS: frozenset[str] = frozenset(
    {
        "accept",
        "add",
        "allow",
        "build",
        "create",
        "deliver",
        "display",
        "enable",
        "export",
        "filter",
        "generate",
        "handle",
        "include",
        "integrate",
        "issue",
        "launch",
        "provide",
        "save",
        "send",
        "share",
        "show",
        "store",
        "support",
        "track",
        "upload",
        "use",
        "view",
        "write",
    }
)

_PROPER_NOUNS: frozenset[str] = frozenset(
    {
        "android",
        "api",
        "csv",
        "faq",
        "google",
        "graphql",
        "hubspot",
        "ios",
        "oauth",
        "pdf",
        "razorpay",
        "rbac",
        "salesforce",
        "saml",
        "stripe",
    }
)


def _normalize_premise_for_client(premise: str, sender: str) -> str:
    """Attribute clause to its speaker so 'The client ...' hypotheses evaluate accurately."""
    stripped = premise.strip()
    if sender == "client":
        resolved = re.sub(r"\b[Oo]ur\s+team\b", "The client", stripped)
        return f"The client wrote: {resolved}"
    return f"The freelancer wrote: {stripped}"


def to_declarative_hypothesis(
    claim_text: str,
    *,
    is_exclusion: bool = False,
    is_client_duty: bool = False,
) -> str:
    """Convert a claim into a declarative hypothesis sentence for NLI (never imperative)."""
    cleaned = claim_text.strip().rstrip(".")
    lower = cleaned.lower()

    if lower.startswith("the client "):
        return f"{cleaned}."

    # Strip leading subject/auxiliary boilerplate while preserving duty action verbs
    if re.match(
        r"^client\s+(?:team\s+)?(?:provides|shares|writes|sends|uploads)\b",
        cleaned,
        re.IGNORECASE,
    ):
        cleaned_body = re.sub(r"^client\s+(?:team\s+)?", "", cleaned, flags=re.IGNORECASE)
        cleaned_body = re.sub(
            r"^(provides|shares|writes|sends|uploads)\b",
            lambda m: m.group(1)[:-1],
            cleaned_body,
            count=1,
            flags=re.IGNORECASE,
        )
    else:
        cleaned_body = re.sub(
            r"^(?:client\s+(?:team\s+)?(?:will|wants|needs|excludes|does\s+not\s+want)\s+)",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )

    cleaned_body = re.sub(
        r"^(?:we[’']ll|we\s+will|we\s+can|our\s+team\s+will)\s+",
        "",
        cleaned_body,
        flags=re.IGNORECASE,
    )
    if is_exclusion:
        cleaned_body = re.sub(
            r"^(?:do\s+not\s+include|do\s+not|don['’]t|never|skip|exclude|"
            r"disallow|forbid|launch\s+without|without|no)\s+",
            "",
            cleaned_body,
            flags=re.IGNORECASE,
        )
        cleaned_body = re.sub(
            r"\s+(?:for\s+now|in\s+phase\s+one)$",
            "",
            cleaned_body,
            flags=re.IGNORECASE,
        )

    words = cleaned_body.split()
    if words:
        first = words[0]
        if (
            first[0].isupper()
            and not (len(first) > 1 and first[1].isupper())
            and first.lower() not in _PROPER_NOUNS
        ):
            cleaned_body = first.lower() + cleaned_body[len(first) :]

    if is_exclusion:
        return f"The client excludes {cleaned_body}."
    if is_client_duty:
        return f"The client will {cleaned_body}."

    first_word_low = cleaned_body.split()[0].lower() if cleaned_body.split() else ""
    if first_word_low == "allow":
        rest = cleaned_body[len("allow") :].strip()
        return f"The client wants {rest}."
    if first_word_low in _IMPERATIVE_VERBS:
        return f"The client wants to {cleaned_body}."
    if (
        first_word_low in {"online", "booking", "invoice", "privacy"}
        and not cleaned_body.endswith("s")
    ):
        article = "an" if first_word_low[0] in "aeiou" else "a"
        return f"The client wants {article} {cleaned_body}."
    return f"The client wants {cleaned_body}."


def _build_exclusion_claim(evidence: ResolvedEvidenceSpan, source_claim: ClaimInput) -> ClaimInput:
    """Create a separate exclusion claim from a negated clause."""
    clause = evidence.full_clause.strip().rstrip(".")
    return ClaimInput(
        claim_text=clause,
        quote=evidence.full_clause,
        sentence_id=evidence.sentence_id,
        occurrence=1,
        proposed_classification="Confirmed",
        proposed_subtype="Confirmed • Exclusion",
        dimension=source_claim.dimension,
        owner="client",
    )


def _build_client_duty_claim(
    evidence: ResolvedEvidenceSpan, source_claim: ClaimInput
) -> ClaimInput:
    """Create a reclassified Client Duty claim from a client-owned clause."""
    clause = evidence.full_clause.strip().rstrip(".")
    return ClaimInput(
        claim_text=clause,
        quote=evidence.full_clause,
        sentence_id=evidence.sentence_id,
        occurrence=1,
        proposed_classification="Confirmed",
        proposed_subtype="Confirmed • Client Duty",
        dimension=source_claim.dimension,
        owner="client",
    )


def _has_ungrounded_overreach(
    claim_text: str,
    premise: str,
    config: VerifierConfig,
) -> bool:
    """Check if claim introduces concrete specifics absent from the cited clause."""
    claim_stems = _content_stems(claim_text) - {_stem_token(t) for t in config.vague_terms}
    if not claim_stems:
        return False
    premise_stems = _content_stems(premise)
    overlap = claim_stems & premise_stems
    ratio = len(overlap) / len(claim_stems)
    return ratio < config.min_grounding_overlap_ratio


def verify_claim(
    claim: ClaimInput | ExtractedCandidate | dict[str, Any],
    messages: Sequence[NormalizedMessage],
    *,
    nli: NLIModelProtocol | None = None,
    config: VerifierConfig | None = None,
    _skip_derived_split: bool = False,
) -> VerificationResult:
    """Pure verification gate (SPEC Section 5): Provenance -> Rules -> NLI.

    Returns a VerificationResult containing classification, subtype, reason, and evidence.
    Never sets Confirmed when NLI is unavailable or provenance fails.
    """
    cfg = config or VerifierConfig()
    parsed = _coerce_claim(claim)
    nli_model = nli if nli is not None else get_nli_model()

    # Step A: Provenance
    if parsed.proposed_classification == "Missing" and not parsed.quote:
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification="Missing",
            subtype=None,
            status="verified",
            reason="Missing topic: not specified in client messages.",
            evidence=None,
        )

    if not parsed.quote or not parsed.quote.strip():
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason="Provenance failed: empty quote.",
            evidence=None,
        )

    evidence = resolve_quote_offsets(
        messages=messages,
        quote=parsed.quote,
        sentence_id=parsed.sentence_id,
        occurrence=parsed.occurrence,
    )
    if evidence is None:
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason="Provenance failed: no exact quote match in messages.",
            evidence=None,
        )

    source_msg = next((m for m in messages if m.message_id == evidence.message_id), None)
    sender = source_msg.sender if source_msg else "client"

    # Step B: Rules applied to the claim's own cited words and full_clause
    clause_negated = _is_negated(evidence.full_clause)
    claim_negated = parsed.proposed_subtype == "Confirmed • Exclusion" or _is_negated(
        parsed.claim_text
    )

    # B1. Negation rule: positive claim against a negated clause -> reject & verify exclusion
    if clause_negated and not claim_negated:
        derived: list[VerificationResult] = []
        if not _skip_derived_split:
            exclusion_claim = _build_exclusion_claim(evidence, parsed)
            derived.append(
                verify_claim(
                    exclusion_claim,
                    messages,
                    nli=nli_model,
                    config=cfg,
                    _skip_derived_split=True,
                )
            )
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason="Negation rule: positive claim cited against a negated clause.",
            evidence=evidence,
            derived_claims=derived,
        )

    # B2. Owner rule: "we/we'll" in a client message means client duty
    is_client_duty_clause = sender == "client" and bool(
        _CLIENT_DUTY_CLAUSE_RE.search(evidence.full_clause)
    )
    is_builder_framed = parsed.owner == "builder" or bool(
        _BUILDER_FRAMING_RE.search(parsed.claim_text)
    )
    if is_client_duty_clause and is_builder_framed and not _skip_derived_split:
        reclassified = _build_client_duty_claim(evidence, parsed)
        derived_duty = verify_claim(
            reclassified,
            messages,
            nli=nli_model,
            config=cfg,
            _skip_derived_split=True,
        )
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason=(
                "Owner rule: first-person commitment in client message is a Client Duty, "
                "not a builder task."
            ),
            evidence=evidence,
            derived_claims=[derived_duty],
        )

    # B3. Vague terms & relative/unanchored date rule applied to the claim's cited words
    vague_hits = _extract_vague_hits(parsed.quote, cfg.vague_terms)
    relative_date_hits: list[str] = []
    if not _EXPLICIT_DATE_RE.search(parsed.quote) and not _EXPLICIT_DATE_RE.search(
        evidence.full_clause
    ):
        for match in _RELATIVE_DATE_RE.finditer(parsed.quote):
            token = match.group(0).strip()
            if token.lower() not in {h.lower() for h in relative_date_hits}:
                relative_date_hits.append(token)
    is_vague = len(vague_hits) > 0 or len(relative_date_hits) > 0

    is_exclusion = clause_negated and claim_negated
    is_client_duty = is_client_duty_clause or parsed.proposed_subtype == "Confirmed • Client Duty"

    placeholder_stems = {_stem_token(w) for w in _GENERIC_PLACEHOLDER_WORDS} | {
        _stem_token(t) for t in cfg.vague_terms
    }
    concrete_stems = _content_stems(parsed.claim_text) - placeholder_stems
    is_underspecified = (not is_exclusion) and (not is_client_duty) and (len(concrete_stems) == 0)

    target_subtype: ClaimSubtype | None = None
    if is_exclusion:
        target_subtype = "Confirmed • Exclusion"
    elif is_client_duty:
        target_subtype = "Confirmed • Client Duty"

    # Step C: NLI verification (cross-encoder/nli-deberta-v3-small on ONNX Runtime)
    if not nli_model.is_available:
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification="Unclear",
            subtype=None,
            status="verified",
            reason="Unverified: NLI model unavailable.",
            evidence=evidence,
            nli_score=None,
            nli_label=None,
            hypothesis=None,
        )

    premise = _normalize_premise_for_client(evidence.full_clause, sender)
    hypothesis = to_declarative_hypothesis(
        parsed.claim_text,
        is_exclusion=is_exclusion,
        is_client_duty=is_client_duty and not is_exclusion,
    )
    pred = nli_model.predict(premise, hypothesis)

    if pred.label == "contradiction" and pred.score >= cfg.nli_thresholds.contradiction_min:
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason=f"NLI contradiction ({pred.score:.2f}): clause contradicts claim.",
            evidence=evidence,
            nli_score=pred.score,
            nli_label=pred.label,
            hypothesis=hypothesis,
        )

    if pred.label == "entailment" and pred.score >= cfg.nli_thresholds.entailment_min:
        if is_vague or is_underspecified:
            if is_underspecified and not is_vague:
                vague_reason = (
                    "Underspecified request: no concrete product type, domain, "
                    "or feature specified."
                )
            elif relative_date_hits and not vague_hits:
                vague_reason = (
                    "Relative or unanchored date requires an exact calendar date: "
                    f"{', '.join(relative_date_hits)}."
                )
            else:
                all_terms = vague_hits + relative_date_hits
                vague_reason = (
                    "Vague quality or timeline term requires clarification: "
                    f"{', '.join(all_terms)}."
                )
            return VerificationResult(
                claim_text=parsed.claim_text,
                dimension=parsed.dimension,
                classification="Unclear",
                subtype=None,
                status="verified",
                reason=vague_reason,
                evidence=evidence,
                nli_score=pred.score,
                nli_label=pred.label,
                hypothesis=hypothesis,
            )
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification="Confirmed",
            subtype=target_subtype,
            status="verified",
            reason="Verified by provenance, rules, and NLI entailment.",
            evidence=evidence,
            nli_score=pred.score,
            nli_label=pred.label,
            hypothesis=hypothesis,
        )

    # Neutral (or low-confidence entailment/contradiction):
    # SPEC 5C: neutral is Unclear for a topic the client raised, otherwise rejected as overreach.
    overreach = _has_ungrounded_overreach(parsed.claim_text, evidence.full_clause, cfg)
    if overreach and not is_vague:
        return VerificationResult(
            claim_text=parsed.claim_text,
            dimension=parsed.dimension,
            classification=None,
            subtype=None,
            status="rejected",
            reason=(
                f"Overreach rejected (NLI {pred.label} {pred.score:.2f}): "
                "claim introduces specifics not raised by client."
            ),
            evidence=evidence,
            nli_score=pred.score,
            nli_label=pred.label,
            hypothesis=hypothesis,
        )

    all_vague = vague_hits + relative_date_hits
    reason_msg = (
        (
            f"Relative or unanchored date ({', '.join(relative_date_hits)}) "
            "requires an exact calendar date."
            if relative_date_hits and not vague_hits
            else f"Vague term ({', '.join(all_vague)}) requires clarification."
        )
        if is_vague
        else f"Topic raised by client needs clarification (NLI {pred.label} {pred.score:.2f})."
    )
    return VerificationResult(
        claim_text=parsed.claim_text,
        dimension=parsed.dimension,
        classification="Unclear",
        subtype=None,
        status="verified",
        reason=reason_msg,
        evidence=evidence,
        nli_score=pred.score,
        nli_label=pred.label,
        hypothesis=hypothesis,
    )


def verify_claims(
    claims: Sequence[ClaimInput | ExtractedCandidate | dict[str, Any]],
    messages: Sequence[NormalizedMessage],
    *,
    nli: NLIModelProtocol | None = None,
    config: VerifierConfig | None = None,
) -> VerificationBatchResult:
    """Verify a batch of candidate claims, separating verified claims and blocked suggestions."""
    verified: list[VerificationResult] = []
    blocked: list[VerificationResult] = []
    covered_dimensions: set[Dimension] = set()
    deferred_missing: list[VerificationResult] = []

    seen_derived_keys: set[tuple[str, int, int]] = set()

    for raw_claim in claims:
        res = verify_claim(raw_claim, messages, nli=nli, config=config)
        if res.status == "rejected":
            blocked.append(res)
            for derived in res.derived_claims:
                if derived.status == "verified" and derived.evidence is not None:
                    key = (
                        derived.evidence.message_id,
                        derived.evidence.start,
                        derived.evidence.end,
                    )
                    if key not in seen_derived_keys:
                        seen_derived_keys.add(key)
                        verified.append(derived)
                        covered_dimensions.add(derived.dimension)
                elif derived.status == "rejected":
                    blocked.append(derived)
        elif res.classification == "Missing":
            deferred_missing.append(res)
        else:
            if res.evidence is not None:
                covered_dimensions.add(res.dimension)
            verified.append(res)

    # Record Missing topics only when nothing else in the thread covers that dimension (SPEC 5A)
    for missing_item in deferred_missing:
        if missing_item.dimension not in covered_dimensions:
            verified.append(missing_item)

    return VerificationBatchResult(verified_claims=verified, blocked_suggestions=blocked)
