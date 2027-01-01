"""Tests for unified LLM client: budget, 429/5xx backoff, fallback, bad JSON, replay, logs."""

import logging
from typing import Any

import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.config import Settings
from app.llm.client import (
    CallBudget,
    GoogleGenAIInvoker,
    LLMBudgetExceededError,
    LLMBudgetExhaustedError,
    LLMClient,
    LLMClientError,
    LLMDisabledError,
    ReplayStore,
)


class SampleSchema(BaseModel):
    answer: str
    count: int


class ScriptedInvoker:
    """Deterministic fake invoker returning scripted responses or raising errors."""

    def __init__(self, steps: list[tuple[str, int] | Exception]) -> None:
        self._steps = steps
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        user_content: str,
        response_schema: type[BaseModel],
        timeout_seconds: float,
    ) -> tuple[str, int]:
        idx = len(self.calls)
        self.calls.append(
            {
                "model": model,
                "system_instruction": system_instruction,
                "user_content": user_content,
                "response_schema": response_schema,
                "timeout_seconds": timeout_seconds,
            }
        )
        step = self._steps[idx]
        if isinstance(step, Exception):
            raise step
        return step


def _live_settings() -> Settings:
    return Settings(
        llm_mode="live",
        gemini_api_key="test-key-not-real",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_model="gemini-2.5-flash",
    )


async def test_429_and_5xx_retry_with_fallback_and_backoff_within_4_calls() -> None:
    """429 and 503 trigger backoff and fallback within 2 attempts/stage and 4 calls total."""
    sleep_calls: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    invoker = ScriptedInvoker(
        [
            genai_errors.APIError(429, {"error": {"message": "rate limited"}}),
            ('{"answer": "ok1", "count": 1}', 100),
            genai_errors.APIError(503, {"error": {"message": "unavailable"}}),
            ('{"answer": "ok2", "count": 2}', 120),
        ]
    )
    client = LLMClient(
        settings=_live_settings(),
        invoker=invoker,
        backoff_base_seconds=0.25,
        sleep_fn=fake_sleep,
    )
    budget = CallBudget(max_calls=4)
    result1 = await client.generate_structured(
        stage="extraction",
        system_instruction="sys",
        user_content="user",
        response_schema=SampleSchema,
        budget=budget,
    )
    result2 = await client.generate_structured(
        stage="divergence",
        system_instruction="sys",
        user_content="user",
        response_schema=SampleSchema,
        budget=budget,
    )

    assert result1.data == SampleSchema(answer="ok1", count=1)
    assert result2.data == SampleSchema(answer="ok2", count=2)
    assert result2.mode == "live"
    assert result2.is_verified_live is True
    assert result1.calls_used == 2
    assert result2.calls_used == 2
    assert budget.calls_used == 4
    assert budget.remaining == 0
    assert invoker.calls[0]["model"] == "gemini-3.5-flash-lite"
    assert invoker.calls[1]["model"] == "gemini-2.5-flash"
    assert invoker.calls[2]["model"] == "gemini-3.5-flash-lite"
    assert invoker.calls[3]["model"] == "gemini-2.5-flash"
    assert sleep_calls == [0.25, 0.25]


async def test_bad_json_and_schema_errors_handled_within_4_calls() -> None:
    """Malformed JSON/schema errors retry/fallback within 2/stage and 4-call budget."""
    async def no_sleep(_: float) -> None:
        return None

    invoker = ScriptedInvoker(
        [
            ("{broken json", 10),
            ('{"answer": "recovered1", "count": 5}', 45),
            ('{"answer": "missing count"}', 12),
            ('{"answer": "recovered2", "count": 7}', 55),
        ]
    )
    client = LLMClient(
        settings=_live_settings(),
        invoker=invoker,
        backoff_base_seconds=0.1,
        sleep_fn=no_sleep,
    )
    budget = CallBudget(max_calls=4)
    result1 = await client.generate_structured(
        stage="extraction",
        system_instruction="sys",
        user_content="user",
        response_schema=SampleSchema,
        budget=budget,
    )
    result2 = await client.generate_structured(
        stage="divergence",
        system_instruction="sys",
        user_content="user",
        response_schema=SampleSchema,
        budget=budget,
    )

    assert result1.data == SampleSchema(answer="recovered1", count=5)
    assert result2.data == SampleSchema(answer="recovered2", count=7)
    assert budget.calls_used == 4
    assert budget.total_tokens == 100


async def test_persistent_429_stops_at_4_calls() -> None:
    """Persistent 429 stops at 2 attempts per stage and never exceeds the 4-call budget."""
    async def no_sleep(_: float) -> None:
        return None

    invoker = ScriptedInvoker(
        [
            genai_errors.APIError(429, {"error": {"message": "limit"}}),
            genai_errors.APIError(429, {"error": {"message": "limit"}}),
            genai_errors.APIError(429, {"error": {"message": "limit"}}),
            genai_errors.APIError(429, {"error": {"message": "limit"}}),
            ('{"answer": "too late", "count": 1}', 10),
        ]
    )
    client = LLMClient(
        settings=_live_settings(),
        invoker=invoker,
        backoff_base_seconds=0.0,
        sleep_fn=no_sleep,
    )
    budget = CallBudget(max_calls=4)
    with pytest.raises(LLMClientError, match="failed after 2 attempt"):
        await client.generate_structured(
            stage="extraction",
            system_instruction="sys",
            user_content="user",
            response_schema=SampleSchema,
            budget=budget,
        )
    assert budget.calls_used == 2

    with pytest.raises(LLMBudgetExhaustedError):
        await client.generate_structured(
            stage="divergence",
            system_instruction="sys",
            user_content="user",
            response_schema=SampleSchema,
            budget=budget,
        )
    assert budget.calls_used == 4

    with pytest.raises(LLMBudgetExceededError):
        await client.generate_structured(
            stage="question_wording",
            system_instruction="sys",
            user_content="user",
            response_schema=SampleSchema,
            budget=budget,
        )

    assert len(invoker.calls) == 4


async def test_timeout_and_budget_exceeded_and_non_retryable_4xx() -> None:
    """Timeouts retry within budget; 400 fails immediately; spent budget raises."""
    async def no_sleep(_: float) -> None:
        return None

    invoker = ScriptedInvoker(
        [
            TimeoutError(),
            ('{"answer": "after timeout", "count": 1}', 20),
        ]
    )
    client = LLMClient(
        settings=_live_settings(),
        invoker=invoker,
        backoff_base_seconds=0.0,
        sleep_fn=no_sleep,
    )
    budget = CallBudget(max_calls=2)
    res = await client.generate_structured(
        stage="extraction",
        system_instruction="sys",
        user_content="user",
        response_schema=SampleSchema,
        budget=budget,
    )
    assert res.data.answer == "after timeout"
    assert budget.remaining == 0

    with pytest.raises(LLMBudgetExceededError):
        await client.generate_structured(
            stage="divergence",
            system_instruction="sys",
            user_content="user",
            response_schema=SampleSchema,
            budget=budget,
        )

    bad_auth_invoker = ScriptedInvoker(
        [genai_errors.APIError(400, {"error": {"message": "bad request"}})]
    )
    bad_client = LLMClient(settings=_live_settings(), invoker=bad_auth_invoker)
    with pytest.raises(LLMClientError):
        await bad_client.generate_structured(
            stage="extraction",
            system_instruction="sys",
            user_content="user",
            response_schema=SampleSchema,
            budget=CallBudget(),
        )
    assert len(bad_auth_invoker.calls) == 1


async def test_replay_and_off_modes_and_no_message_text_in_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Replay returns mode='replay', off raises, and logs never contain client message text."""
    canary = "SECRET_CLIENT_MESSAGE_CANARY_9911"
    caplog.set_level(logging.DEBUG, logger="app.llm")

    # Off mode
    off_client = LLMClient(settings=Settings(llm_mode="off"))
    with pytest.raises(LLMDisabledError):
        await off_client.generate_structured(
            stage="extraction",
            system_instruction="sys",
            user_content=canary,
            response_schema=SampleSchema,
            budget=CallBudget(),
        )

    # Replay mode
    replay_store = ReplayStore(entries={"extraction": {"answer": "from_replay", "count": 4}})
    replay_client = LLMClient(
        settings=Settings(llm_mode="replay"),
        replay_store=replay_store,
    )
    budget = CallBudget()
    replay_res = await replay_client.generate_structured(
        stage="extraction",
        system_instruction="sys",
        user_content=canary,
        response_schema=SampleSchema,
        budget=budget,
    )
    assert replay_res.mode == "replay"
    assert replay_res.is_verified_live is False
    assert replay_res.data == SampleSchema(answer="from_replay", count=4)

    # Live mode with error + recovery
    invoker = ScriptedInvoker(
        [
            ("{invalid", 0),
            ('{"answer": "live_ok", "count": 9}', 80),
        ]
    )
    live_client = LLMClient(
        settings=_live_settings(),
        invoker=invoker,
        backoff_base_seconds=0.0,
    )
    await live_client.generate_structured(
        stage="extraction",
        system_instruction="sys",
        user_content=canary,
        response_schema=SampleSchema,
        budget=CallBudget(),
    )

    combined_logs = "\n".join(record.getMessage() for record in caplog.records)
    assert canary not in combined_logs
    assert "from_replay" not in combined_logs
    assert "live_ok" not in combined_logs
    assert "llm_call" in combined_logs


async def test_google_genai_invoker_never_sends_sampling_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify GoogleGenAIInvoker omits temperature, top_p, top_k, and tools."""
    captured: dict[str, Any] = {}

    class FakeResponse:
        text = '{"answer": "ok", "count": 1}'
        usage_metadata = type("Usage", (), {"total_token_count": 42})()

    class FakeAsyncModels:
        async def generate_content(self, **kwargs: Any) -> FakeResponse:
            captured.update(kwargs)
            return FakeResponse()

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.aio = type("Aio", (), {"models": FakeAsyncModels()})()

    monkeypatch.setattr("app.llm.client.genai.Client", FakeClient)

    invoker = GoogleGenAIInvoker(api_key="dummy-key")
    raw_text, tokens = await invoker.generate(
        model="gemini-3.5-flash-lite",
        system_instruction="sys",
        user_content="hello",
        response_schema=SampleSchema,
        timeout_seconds=10.0,
    )

    assert tokens == 42
    assert "ok" in raw_text
    config = captured["config"]
    assert config.temperature is None
    assert config.top_p is None
    assert config.top_k is None
    assert config.tools is None
    assert config.response_mime_type == "application/json"
    assert config.response_schema is None
    assert isinstance(config.response_json_schema, dict)
    assert "answer" in config.response_json_schema["properties"]
    assert "maxItems" not in str(config.response_json_schema)
