"""Unit tests for Pydantic v2 domain schema validation."""

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.domain import (
    DIMENSIONS,
    AnalysisRunCreate,
    ClaimCreate,
    ConflictCreate,
    EvidenceCreate,
)


def test_dimensions_count_and_names() -> None:
    """All 13 scoping dimensions from SPEC section 4 are present."""
    assert len(DIMENSIONS) == 13
    assert "goals_product" in DIMENSIONS
    assert "acceptance_signoff" in DIMENSIONS


def test_evidence_rejects_invalid_offsets() -> None:
    """EvidenceCreate rejects negative start or end <= start."""
    with pytest.raises(ValidationError):
        EvidenceCreate(
            claim_id=uuid.uuid4(),
            message_id=uuid.uuid4(),
            start=-1,
            end=5,
            full_clause="test",
        )

    with pytest.raises(ValidationError):
        EvidenceCreate(
            claim_id=uuid.uuid4(),
            message_id=uuid.uuid4(),
            start=5,
            end=5,
            full_clause="test",
        )


def test_conflict_rejects_same_evidence() -> None:
    """ConflictCreate rejects identical evidence IDs."""
    ev_id = uuid.uuid4()
    with pytest.raises(ValidationError):
        ConflictCreate(
            project_id=uuid.uuid4(),
            evidence_a_id=ev_id,
            evidence_b_id=ev_id,
            status="open",
        )


def test_analysis_run_enforces_four_call_budget() -> None:
    """AnalysisRunCreate enforces max 4 LLM calls per Spec invariant 9."""
    with pytest.raises(ValidationError):
        AnalysisRunCreate(
            project_id=uuid.uuid4(),
            status="failed",
            llm_calls=5,
            mode="live",
        )


def test_claim_rejects_unknown_dimension_or_classification() -> None:
    """ClaimCreate rejects invalid classification or dimension."""
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(
            {
                "project_id": uuid.uuid4(),
                "claim_text": "Do something",
                "classification": "Invalid",
                "dimension": "goals_product",
                "status": "pending",
            }
        )

    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(
            {
                "project_id": uuid.uuid4(),
                "claim_text": "Do something",
                "classification": "Confirmed",
                "dimension": "unknown_dimension",
                "status": "pending",
            }
        )
