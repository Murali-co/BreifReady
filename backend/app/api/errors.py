"""Consistent structured API error handling."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.llm.client import LLMClientError
from app.pipeline.divergence import HypotheticalLeakError
from app.pipeline.normalizer import NormalizationError


class ErrorDetail(BaseModel):
    """Consistent error body structure."""

    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    """Top-level API error envelope."""

    error: ErrorDetail


class APIError(Exception):
    """Domain/HTTP error rendered using ErrorResponse."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent JSON error handlers to FastAPI."""

    @app.exception_handler(APIError)
    async def handle_api_error(_req: Request, exc: APIError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.message, details=exc.details)
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_req: Request, exc: HTTPException) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                code=f"http_{exc.status_code}",
                message=str(exc.detail),
                details=None,
            )
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_req: Request, exc: RequestValidationError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                code="validation_error",
                message="Request validation failed.",
                details=exc.errors(),
            )
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(NormalizationError)
    async def handle_normalization_error(_req: Request, exc: NormalizationError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(code="invalid_message", message=str(exc), details=None)
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(HypotheticalLeakError)
    async def handle_hypothetical_leak(_req: Request, exc: HypotheticalLeakError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(code="hypothesis_isolation_violation", message=str(exc), details=None)
        )
        return JSONResponse(status_code=400, content=payload.model_dump())

    @app.exception_handler(LLMClientError)
    async def handle_llm_error(_req: Request, exc: LLMClientError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(code="llm_unavailable", message=str(exc), details=None)
        )
        return JSONResponse(status_code=503, content=payload.model_dump())
