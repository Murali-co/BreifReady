"""Per-project secret token generation and constant-time verification."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import APIError
from app.db.models import Project


def generate_project_token() -> tuple[str, str]:
    """Generate (raw_secret_token, sha256_hex_hash)."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_project_token(raw_token)


def hash_project_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of a project secret token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def default_expiry(ttl_days: int) -> datetime:
    """Return UTC expiration timestamp for a newly created project."""
    return datetime.now(UTC) + timedelta(days=ttl_days)


def extract_bearer_or_header_token(
    x_project_token: Annotated[str | None, Header(alias="X-Project-Token")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str:
    """Extract secret token from X-Project-Token or Authorization: Bearer."""
    if x_project_token and x_project_token.strip():
        return x_project_token.strip()
    if authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    raise APIError(
        status_code=401,
        code="missing_project_token",
        message="Missing project secret token (provide X-Project-Token or Bearer token).",
    )


async def load_authorized_project(
    *,
    session: AsyncSession,
    project_id: uuid.UUID,
    raw_token: str,
) -> Project:
    """Fetch project and verify secret token + expiry (prevents cross-project UUID access)."""
    result = await session.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise APIError(
            status_code=404,
            code="project_not_found",
            message="Project not found.",
        )

    candidate_hash = hash_project_token(raw_token)
    if not hmac.compare_digest(candidate_hash, project.access_token_hash):
        raise APIError(
            status_code=403,
            code="invalid_project_token",
            message="Invalid project secret token.",
        )

    if project.expires_at is not None and project.expires_at <= datetime.now(UTC):
        raise APIError(
            status_code=403,
            code="project_token_expired",
            message="Project access token has expired.",
        )

    return project
