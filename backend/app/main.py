"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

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
