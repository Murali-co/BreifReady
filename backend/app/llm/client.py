"""Single structured LLM client wrapping google-genai with strict 4-call budget."""

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, Protocol, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.schemas.domain import LLMMode

logger = logging.getLogger("app.llm")

SchemaT = TypeVar("SchemaT", bound=BaseModel)

MAX_ANALYSIS_LLM_CALLS = 4


class LLMClientError(RuntimeError):
    """Base error for LLM client failures."""


class LLMDisabledError(LLMClientError):
    """Raised when LLM_MODE is 'off' and an LLM call is requested."""


class LLMAuthenticationError(LLMClientError):
    """Raised when live mode is enabled without a valid GEMINI_API_KEY."""


class LLMBudgetExceededError(LLMClientError):
    """Raised when an operation attempts to exceed the 4-call budget."""


class LLMBudgetExhaustedError(LLMClientError):
    """Raised when retries/fallbacks exhaust the available call budget."""


@dataclass(frozen=True)
class LLMCallRecord:
    """Sanitized telemetry for one LLM call attempt (contains no message text)."""

    stage: str
    model: str
    attempt: int
    mode: LLMMode
    status: str
    status_code: int | None
    latency_ms: float
    tokens: int
    used_fallback: bool
    error_type: str | None = None


@dataclass
class CallBudget:
    """Strict call counter across a single analysis run (max 4 calls total)."""

    max_calls: int = MAX_ANALYSIS_LLM_CALLS
    calls_used: int = 0
    total_tokens: int = 0
    records: list[LLMCallRecord] = field(default_factory=list)

    @property
    def remaining(self) -> int:
        return max(0, self.max_calls - self.calls_used)

    def reserve_call(self) -> int:
        """Reserve one call slot or raise LLMBudgetExceededError."""
        if self.calls_used >= self.max_calls:
            raise LLMBudgetExceededError(
                f"LLM call budget exceeded ({self.calls_used}/{self.max_calls} calls used)."
            )
        self.calls_used += 1
        return self.calls_used

    def record(self, entry: LLMCallRecord) -> None:
        self.total_tokens += max(0, entry.tokens)
        self.records.append(entry)


@dataclass(frozen=True)
class LLMResult(Generic[SchemaT]):
    """Validated structured response returned by the LLM client."""

    data: SchemaT
    mode: LLMMode
    is_verified_live: bool
    model: str
    calls_used: int
    tokens: int
    latency_ms: float


class ReplayStore:
    """Loads recorded JSON responses from disk or memory for replay mode."""

    def __init__(
        self,
        replay_dir: Path | None = None,
        entries: dict[str, dict[str, Any] | str] | None = None,
    ) -> None:
        self._replay_dir = replay_dir
        self._entries: dict[str, str] = {}
        if entries:
            for key, value in entries.items():
                self._entries[key] = value if isinstance(value, str) else json.dumps(value)

    @staticmethod
    def compute_key(stage: str, user_content: str) -> str:
        digest = hashlib.sha256(user_content.encode("utf-8")).hexdigest()[:16]
        return f"{stage}:{digest}"

    def get(self, stage: str, user_content: str, replay_key: str | None = None) -> str:
        """Return recorded JSON payload by explicit replay_key, content hash, or stage."""
        candidates: list[str] = []
        if replay_key:
            candidates.append(replay_key)
        candidates.append(self.compute_key(stage, user_content))
        candidates.append(stage)

        for key in candidates:
            if key in self._entries:
                return self._entries[key]

        if self._replay_dir and self._replay_dir.is_dir():
            for key in candidates:
                safe_name = key.replace(":", "_") + ".json"
                path = self._replay_dir / safe_name
                if path.is_file():
                    return path.read_text(encoding="utf-8")

        raise LLMClientError(f"No replay fixture found for stage '{stage}'.")


class GenAIInvoker(Protocol):
    """Protocol for invoking Gemini structured generation (allows clean test injection)."""

    async def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[BaseModel],
        timeout_seconds: float,
    ) -> tuple[str, int]:
        """Return (raw_json_text, total_tokens)."""


_GEMINI_UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
    }
)


def _strip_gemini_schema_constraints(node: Any) -> Any:
    """Remove length/range bounds that hit Gemini FSM limits; Pydantic validates post-call."""
    if isinstance(node, dict):
        return {
            k: _strip_gemini_schema_constraints(v)
            for k, v in node.items()
            if k not in _GEMINI_UNSUPPORTED_SCHEMA_KEYS
        }
    if isinstance(node, list):
        return [_strip_gemini_schema_constraints(item) for item in node]
    return node


class GoogleGenAIInvoker:
    """Real google-genai SDK invoker using async client and structured JSON output."""

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(api_key=api_key)

    async def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[BaseModel],
        timeout_seconds: float,
    ) -> tuple[str, int]:
        # Per Spec Section 9: do NOT send temperature, top_p, or top_k; no tools.
        clean_schema = _strip_gemini_schema_constraints(response_schema.model_json_schema())
        config = genai_types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_json_schema=clean_schema,
            http_options=genai_types.HttpOptions(timeout=max(1, int(timeout_seconds * 1000))),
        )
        response = await self._client.aio.models.generate_content(
            model=model,
            contents=user_content,
            config=config,
        )
        raw_text = response.text or ""
        tokens = 0
        if response.usage_metadata and response.usage_metadata.total_token_count is not None:
            tokens = int(response.usage_metadata.total_token_count)
        return raw_text, tokens


def _default_replay_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "eval" / "replay"


class LLMClient:
    """Unified structured LLM client enforcing budget, retries, fallback, and safe logging."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        invoker: GenAIInvoker | None = None,
        replay_store: ReplayStore | None = None,
        timeout_seconds: float = 25.0,
        backoff_base_seconds: float = 0.5,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings or get_settings()
        self._invoker = invoker
        self._replay_store = replay_store or ReplayStore(replay_dir=_default_replay_dir())
        self._timeout_seconds = timeout_seconds
        self._backoff_base_seconds = backoff_base_seconds
        self._sleep_fn = sleep_fn

    def _get_live_invoker(self) -> GenAIInvoker:
        if self._invoker is not None:
            return self._invoker
        if not self._settings.gemini_api_key.strip():
            raise LLMAuthenticationError("GEMINI_API_KEY is required when LLM_MODE='live'.")
        self._invoker = GoogleGenAIInvoker(api_key=self._settings.gemini_api_key)
        return self._invoker

    @staticmethod
    def _is_retryable_api_error(exc: genai_errors.APIError) -> tuple[bool, int | None]:
        code = getattr(exc, "code", None)
        if isinstance(code, int) and (code == 429 or 500 <= code < 600):
            return True, code
        return False, code if isinstance(code, int) else None

    async def generate_structured(
        self,
        *,
        stage: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[SchemaT],
        budget: CallBudget,
        replay_key: str | None = None,
    ) -> LLMResult[SchemaT]:
        """Run one structured generation request within the shared CallBudget."""
        mode: LLMMode = self._settings.llm_mode

        if mode == "off":
            logger.info("llm_call_skipped stage=%s mode=off", stage)
            raise LLMDisabledError("LLM_MODE is 'off'; live LLM calls are disabled.")

        if mode == "replay":
            call_num = budget.reserve_call()
            t0 = time.monotonic()
            raw_json = self._replay_store.get(stage, user_content, replay_key=replay_key)
            parsed = response_schema.model_validate_json(raw_json)
            latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
            budget.record(
                LLMCallRecord(
                    stage=stage,
                    model="replay",
                    attempt=call_num,
                    mode="replay",
                    status="ok",
                    status_code=200,
                    latency_ms=latency_ms,
                    tokens=0,
                    used_fallback=False,
                )
            )
            logger.info(
                "llm_call stage=%s mode=replay model=replay attempt=%d status=ok latency_ms=%.2f",
                stage,
                call_num,
                latency_ms,
            )
            return LLMResult(
                data=parsed,
                mode="replay",
                is_verified_live=False,
                model="replay",
                calls_used=1,
                tokens=0,
                latency_ms=latency_ms,
            )

        # Live mode
        if budget.remaining <= 0:
            budget.reserve_call()
        invoker = self._get_live_invoker()
        primary = self._settings.gemini_model
        fallback = self._settings.gemini_fallback_model.strip()
        has_fallback = bool(fallback and fallback != primary)

        local_attempt = 0
        last_error: Exception | None = None
        total_latency_ms = 0.0
        total_tokens = 0
        calls_for_this_stage = 0

        while budget.remaining > 0:
            local_attempt += 1
            use_fallback = has_fallback and local_attempt >= 2
            model_name = fallback if use_fallback else primary
            global_call_num = budget.reserve_call()
            calls_for_this_stage += 1
            t0 = time.monotonic()

            try:
                raw_text, tokens = await asyncio.wait_for(
                    invoker.generate(
                        model=model_name,
                        system_instruction=system_instruction,
                        user_content=user_content,
                        response_schema=response_schema,
                        timeout_seconds=self._timeout_seconds,
                    ),
                    timeout=self._timeout_seconds,
                )
                parsed = response_schema.model_validate_json(raw_text)
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                total_latency_ms += latency_ms
                total_tokens += tokens
                budget.record(
                    LLMCallRecord(
                        stage=stage,
                        model=model_name,
                        attempt=global_call_num,
                        mode="live",
                        status="ok",
                        status_code=200,
                        latency_ms=latency_ms,
                        tokens=tokens,
                        used_fallback=use_fallback,
                    )
                )
                logger.info(
                    "llm_call stage=%s mode=live model=%s attempt=%d status=ok "
                    "latency_ms=%.2f tokens=%d fallback=%s",
                    stage,
                    model_name,
                    global_call_num,
                    latency_ms,
                    tokens,
                    use_fallback,
                )
                return LLMResult(
                    data=parsed,
                    mode="live",
                    is_verified_live=True,
                    model=model_name,
                    calls_used=calls_for_this_stage,
                    tokens=total_tokens,
                    latency_ms=round(total_latency_ms, 2),
                )

            except genai_errors.APIError as exc:
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                total_latency_ms += latency_ms
                retryable, status_code = self._is_retryable_api_error(exc)
                budget.record(
                    LLMCallRecord(
                        stage=stage,
                        model=model_name,
                        attempt=global_call_num,
                        mode="live",
                        status="retryable_error" if retryable else "fatal_error",
                        status_code=status_code,
                        latency_ms=latency_ms,
                        tokens=0,
                        used_fallback=use_fallback,
                        error_type=type(exc).__name__,
                    )
                )
                logger.warning(
                    "llm_call stage=%s mode=live model=%s attempt=%d status=api_error "
                    "code=%s latency_ms=%.2f fallback=%s",
                    stage,
                    model_name,
                    global_call_num,
                    status_code,
                    latency_ms,
                    use_fallback,
                )
                last_error = exc
                if not retryable:
                    raise LLMClientError(
                        f"Non-retryable Gemini API error (code={status_code}) on stage '{stage}'."
                    ) from exc

            except TimeoutError as exc:
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                total_latency_ms += latency_ms
                budget.record(
                    LLMCallRecord(
                        stage=stage,
                        model=model_name,
                        attempt=global_call_num,
                        mode="live",
                        status="timeout",
                        status_code=408,
                        latency_ms=latency_ms,
                        tokens=0,
                        used_fallback=use_fallback,
                        error_type="TimeoutError",
                    )
                )
                logger.warning(
                    "llm_call stage=%s mode=live model=%s attempt=%d status=timeout "
                    "latency_ms=%.2f fallback=%s",
                    stage,
                    model_name,
                    global_call_num,
                    latency_ms,
                    use_fallback,
                )
                last_error = exc

            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
                total_latency_ms += latency_ms
                budget.record(
                    LLMCallRecord(
                        stage=stage,
                        model=model_name,
                        attempt=global_call_num,
                        mode="live",
                        status="invalid_json",
                        status_code=None,
                        latency_ms=latency_ms,
                        tokens=0,
                        used_fallback=use_fallback,
                        error_type=type(exc).__name__,
                    )
                )
                logger.warning(
                    "llm_call stage=%s mode=live model=%s attempt=%d status=invalid_json "
                    "error_type=%s latency_ms=%.2f fallback=%s",
                    stage,
                    model_name,
                    global_call_num,
                    type(exc).__name__,
                    latency_ms,
                    use_fallback,
                )
                last_error = exc

            if budget.remaining > 0 and self._backoff_base_seconds > 0:
                delay = self._backoff_base_seconds * (2 ** (local_attempt - 1))
                await self._sleep_fn(delay)

        raise LLMBudgetExhaustedError(
            f"Exhausted LLM call budget ({budget.calls_used}/{budget.max_calls}) "
            f"on stage '{stage}'."
        ) from last_error
