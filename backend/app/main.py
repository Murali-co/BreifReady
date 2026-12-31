"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.errors import ErrorDetail, ErrorResponse, register_exception_handlers
from app.api.projects import router as projects_router
from app.api.rate_limit import SlidingWindowRateLimiter
from app.config import get_settings
from app.pipeline.nli import load_nli_model


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    service: str
    version: str
    llm_mode: str
    nli_available: bool = False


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
    async def health() -> HealthResponse:
        """Return service readiness status."""
        nli_model = load_nli_model()
        return HealthResponse(
            status="ok",
            service="briefready-backend",
            version=settings.app_version,
            llm_mode=settings.llm_mode,
            nli_available=nli_model.is_available,
        )

    return app


app = create_app()
