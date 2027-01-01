"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel
from sqlalchemy import text

from app.api.errors import ErrorDetail, ErrorResponse, register_exception_handlers
from app.api.projects import router as projects_router
from app.api.rate_limit import SlidingWindowRateLimiter
from app.config import get_settings
from app.db.session import create_engine, create_session_factory
from app.pipeline.nli import load_nli_model


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    service: str
    version: str
    llm_mode: str
    database_ok: bool = False
    nli_available: bool = False
    gemini_key_configured: bool = False
    gemini_primary_model: str = ""
    gemini_fallback_model: str = ""
    gemini_primary_ok: bool | None = None
    gemini_fallback_ok: bool | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Load startup singletons such as the NLI ONNX session once."""
    load_nli_model()
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    rate_limiter = SlidingWindowRateLimiter(settings.rate_limit_per_minute)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.state.rate_limiter = rate_limiter

    register_exception_handlers(app)

    @app.middleware("http")
    async def request_guards(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # 1. Request size limit
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                size = int(content_length)
            except ValueError:
                err = ErrorResponse(
                    error=ErrorDetail(
                        code="invalid_content_length",
                        message="Invalid Content-Length header.",
                    )
                )
                return JSONResponse(status_code=400, content=err.model_dump())
            if size > settings.max_request_bytes:
                err = ErrorResponse(
                    error=ErrorDetail(
                        code="request_too_large",
                        message=f"Request exceeds {settings.max_request_bytes} bytes limit.",
                    )
                )
                return JSONResponse(status_code=413, content=err.model_dump())

        # 2. Per-IP sliding window rate limit (exempt /health)
        if request.url.path != "/health":
            client_ip = request.client.host if request.client else "unknown"
            allowed, retry_after = rate_limiter.check(client_ip)
            if not allowed:
                err = ErrorResponse(
                    error=ErrorDetail(
                        code="rate_limited",
                        message="Too many requests; please retry shortly.",
                        details={"retry_after_seconds": retry_after},
                    )
                )
                return JSONResponse(
                    status_code=429,
                    content=err.model_dump(),
                    headers={"Retry-After": str(retry_after)},
                )

        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(projects_router)

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health(
        probe_llm: bool = Query(default=False),
    ) -> HealthResponse:
        """Return service readiness status for DB, NLI model, Gemini key, and models."""
        nli_model = load_nli_model()
        db_ok = False
        engine = None
        try:
            engine = create_engine()
            factory = create_session_factory(engine)
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
        finally:
            if engine is not None:
                await engine.dispose()

        key_ok = bool(settings.gemini_api_key.strip())
        primary_ok: bool | None = None
        fallback_ok: bool | None = None
        if probe_llm and key_ok and settings.llm_mode == "live":
            client = genai.Client(api_key=settings.gemini_api_key)
            for idx, model_name in enumerate(
                (settings.gemini_model, settings.gemini_fallback_model)
            ):
                try:
                    resp = await client.aio.models.generate_content(
                        model=model_name,
                        contents="Reply with OK",
                        config=genai_types.GenerateContentConfig(temperature=0.0),
                    )
                    ok = bool((resp.text or "").strip())
                except Exception:
                    ok = False
                if idx == 0:
                    primary_ok = ok
                else:
                    fallback_ok = ok

        overall_ok = db_ok and (
            not probe_llm or ((primary_ok is not False) and (fallback_ok is not False))
        )
        return HealthResponse(
            status="ok" if overall_ok else "degraded",
            service="briefready-backend",
            version=settings.app_version,
            llm_mode=settings.llm_mode,
            database_ok=db_ok,
            nli_available=nli_model.is_available,
            gemini_key_configured=key_ok,
            gemini_primary_model=settings.gemini_model,
            gemini_fallback_model=settings.gemini_fallback_model,
            gemini_primary_ok=primary_ok,
            gemini_fallback_ok=fallback_ok,
        )

    return app


app = create_app()
