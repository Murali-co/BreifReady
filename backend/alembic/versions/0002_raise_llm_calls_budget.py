"""Raise analysis_runs.llm_calls budget check constraint from 4 to 6.

Revision ID: 0002_raise_llm_calls_budget
Revises: 0001_initial_schema
Create Date: 2027-01-01 12:45:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_raise_llm_calls_budget"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Allow up to 6 LLM calls per analysis run."""
    op.drop_constraint("ck_analysis_runs_llm_calls_budget", "analysis_runs", type_="check")
    op.create_check_constraint(
        "ck_analysis_runs_llm_calls_budget",
        "analysis_runs",
        "llm_calls >= 0 AND llm_calls <= 6",
    )


def downgrade() -> None:
    """Restore the 4-call check constraint."""
    op.drop_constraint("ck_analysis_runs_llm_calls_budget", "analysis_runs", type_="check")
    op.create_check_constraint(
        "ck_analysis_runs_llm_calls_budget",
        "analysis_runs",
        "llm_calls >= 0 AND llm_calls <= 4",
    )
