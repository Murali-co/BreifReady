"""FreelanceScopeBench schema for 40 threads (12 dev / 28 test across 4 project domains)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

BenchDomain = Literal["website", "store", "dashboard", "api"]
BenchSplit = Literal["dev", "test"]
LabelProvenance = Literal["AI-drafted, needs human labels", "human-labeled"]


class ExpectedClaimAnnotation(BaseModel):
    """Ground-truth scoping claim annotation with exact UTF-32 code-point evidence span."""

    claim_text: str = Field(min_length=1)
    classification: Literal["Confirmed", "Unclear", "Missing"]
    subtype: Literal[
        "Confirmed • Exclusion",
        "Confirmed • Client Duty",
        "Unclear • Conflict Flagged",
    ] | None = None
    dimension: str = Field(min_length=1)
    exact_quote: str | None = None
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    is_hard_constraint: bool = False
    is_overreach_or_vague_bait: bool = False

    @model_validator(mode="after")
    def validate_offsets(self) -> ExpectedClaimAnnotation:
        has_any_offset = self.char_start is not None or self.char_end is not None
        if has_any_offset and (
            self.char_start is None or self.char_end is None or self.char_end <= self.char_start
        ):
            raise ValueError("Expected claim offsets must satisfy 0 <= char_start < char_end.")
        return self


class ExpectedConflictPair(BaseModel):
    """Expected contradiction pair across turns anchored by verbatim quote substrings."""

    quote_a: str = Field(min_length=1)
    quote_b: str = Field(min_length=1)
    retired_rule_substring: str | None = None


class BenchReplayCandidate(BaseModel):
    """Recorded candidate extraction entry used for deterministic offline evaluation runs."""

    claim_text: str = Field(min_length=1)
    quote: str | None = None
    sentence_id: str | None = None
    occurrence: int = Field(default=1, ge=1)
    proposed_classification: Literal["Confirmed", "Unclear", "Missing"]
    dimension: str = Field(min_length=1)
    owner: Literal["client", "builder", "shared", "unspecified"] = "unspecified"


class BenchTurn(BaseModel):
    """Single immutable message turn in a benchmark thread."""

    turn_number: int = Field(ge=1)
    sender: Literal["client", "freelancer"] = "client"
    raw_text: str = Field(min_length=1)
    expected_claims: list[ExpectedClaimAnnotation] = Field(default_factory=list)
    expected_conflicts: list[ExpectedConflictPair] = Field(default_factory=list)
    expected_impact_areas: list[str] = Field(default_factory=list)
    expected_primary_decision_keyword: str | None = None
    replay_candidates: list[BenchReplayCandidate] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_quote_codepoints(self) -> BenchTurn:
        for item in self.expected_claims:
            if (
                item.exact_quote is not None
                and item.char_start is not None
                and item.char_end is not None
            ):
                sliced = self.raw_text[item.char_start : item.char_end]
                if sliced != item.exact_quote:
                    raise ValueError(
                        f"Turn M{self.turn_number} offset mismatch for {item.exact_quote!r}: "
                        f"got {sliced!r} at [{item.char_start}:{item.char_end}]."
                    )
        return self


class BenchThread(BaseModel):
    """Full benchmark thread specification."""

    thread_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    domain: BenchDomain
    split: BenchSplit
    frozen: bool = False
    label_provenance: LabelProvenance
    turns: list[BenchTurn] = Field(min_length=1)
    notes: str = ""

    @model_validator(mode="after")
    def validate_test_split_policy(self) -> BenchThread:
        if self.split == "test" and self.label_provenance == "human-labeled" and not self.frozen:
            raise ValueError("Human-labeled test threads must be frozen.")
        turn_nums = [t.turn_number for t in self.turns]
        if turn_nums != list(range(1, len(turn_nums) + 1)):
            raise ValueError("Turn numbers must be sequential starting at 1.")
        return self


class BenchSlot(BaseModel):
    """Slot entry in the canonical 40-thread FreelanceScopeBench manifest."""

    slot_id: str = Field(min_length=1)
    domain: BenchDomain
    split: BenchSplit
    status: Literal["drafted", "awaiting_human_authoring_and_freeze"]
    frozen: bool = False
    label_provenance: LabelProvenance | None = None
    thread_file: str | None = None


class BenchManifest(BaseModel):
    """Canonical 40-thread manifest (10 per domain, 12 dev / 28 test)."""

    benchmark_name: str = "FreelanceScopeBench"
    version: str = "0.1.0"
    total_threads_target: int = 40
    slots: list[BenchSlot]

    @model_validator(mode="after")
    def validate_quotas(self) -> BenchManifest:
        if len(self.slots) != self.total_threads_target:
            raise ValueError(f"Expected {self.total_threads_target} slots, got {len(self.slots)}.")
        domain_counts: dict[BenchDomain, int] = {
            "website": 0,
            "store": 0,
            "dashboard": 0,
            "api": 0,
        }
        split_counts: dict[BenchSplit, int] = {"dev": 0, "test": 0}
        for slot in self.slots:
            domain_counts[slot.domain] += 1
            split_counts[slot.split] += 1
        for dom, cnt in domain_counts.items():
            if cnt != 10:
                raise ValueError(f"Domain '{dom}' must have 10 threads, got {cnt}.")
        if split_counts["dev"] != 12 or split_counts["test"] != 28:
            raise ValueError(f"Split must be 12 dev / 28 test, got {split_counts}.")
        return self
