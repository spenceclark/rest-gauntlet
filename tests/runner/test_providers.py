import asyncio
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from rest_gauntlet.analysis.measures import provider_wait_seconds, run_seconds
from rest_gauntlet.contracts import Answered, LimitName, ModelConfig, RunOutcome, RunRecord
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    ProviderModels,
    SpendLedger,
    check_config,
    estimated_cost,
    uncached_equivalent,
)
from rest_gauntlet.runner import recorder as recorder_module
from rest_gauntlet.runner.pricing import worst_case
from rest_gauntlet.stubs import StubStrategy, stub_gateway_factory, stub_spec

from .helpers import (
    ANTHROPIC_TEXT,
    ANTHROPIC_TOOL,
    CASE,
    CHAT_TEXT,
    CHAT_TOOL,
    DEEPSEEK,
    HAIKU,
    KEYS,
    LIMITS,
    LUNA,
    OPENAI_TEXT,
    OPENAI_TOOL,
    PRICES,
    QWEN,
    Provider,
    anthropic_reply,
    openai_reply,
    openrouter_reply,
    run_provider,
)

ANTHROPIC_WRITE = {
    "input_tokens": 100,
    "cache_read_input_tokens": 0,
    "cache_creation_input_tokens": 2000,
    "cache_creation": {"ephemeral_5m_input_tokens": 2000, "ephemeral_1h_input_tokens": 0},
    "output_tokens": 50,
    "output_tokens_details": {"thinking_tokens": 20},
}
ANTHROPIC_READ = {
    "input_tokens": 100,
    "cache_read_input_tokens": 2000,
    "cache_creation_input_tokens": 0,
    "output_tokens": 10,
}
OPENAI_USAGE = {
    "input_tokens": 12000,
    "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 7000},
    "output_tokens": 100,
    "output_tokens_details": {"reasoning_tokens": 60},
    "total_tokens": 12100,
}
OPENROUTER_USAGE = {
    "prompt_tokens": 10339,
    "completion_tokens": 60,
    "total_tokens": 10399,
    "prompt_tokens_details": {"cached_tokens": 10000, "cache_write_tokens": 300},
    "completion_tokens_details": {"reasoning_tokens": 40},
    "cost": 0.0000123,
    "is_byok": False,
}


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "_RETRY_SECONDS", 0)
    monkeypatch.setattr(recorder_module, "_PROVIDER_RETRY_SECONDS", 0)


def check_answered(record: RunRecord) -> None:
    assert record.error is None
    assert record.outcome is RunOutcome.COMPLETED
    assert record.answer == Answered(value=12)
    assert len(record.usage) == 2
    assert len(record.tool_calls) == len(record.gateway_events) == 1
    assert RunRecord.model_validate_json(record.model_dump_json()) == record


async def test_anthropic_route() -> None:
    provider = Provider(
        anthropic_reply(ANTHROPIC_TOOL, usage=ANTHROPIC_WRITE),
        anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ),
    )
    record = await run_provider(HAIKU, provider)
    check_answered(record)
    first, second = record.usage
    assert (first.uncached_input_tokens, first.cache_read_tokens) == (100, 0)
    assert (first.cache_write_5m_tokens, first.cache_write_1h_tokens) == (2000, 0)
    assert (first.output_tokens, first.reasoning_tokens) == (50, 20)
    assert (first.request_id, first.native) == ("req_1", ANTHROPIC_WRITE)
    assert (second.cache_read_tokens, second.cache_write_5m_tokens) == (2000, 0)
    assert second.reasoning_tokens is None

    price = PRICES.find(HAIKU)
    # (100 x 0.10 + 2000 x 0.125 + 50 x 0.50) / 1M, then every input token at 0.10.
    assert estimated_cost(first, price) == Decimal("0.000285")
    assert uncached_equivalent(first, price) == Decimal("0.000235")
    assert estimated_cost(second, price) == Decimal("0.000035")

    assert provider.requests[0].url.host == "api.anthropic.com"
    body = provider.bodies[0]
    assert not body.get("stream")
    assert body["cache_control"]["type"] == "ephemeral"
    assert body["system"][-1]["cache_control"]["type"] == "ephemeral"
    assert body["max_tokens"] == 4000


async def test_openai_route() -> None:
    provider = Provider(
        openai_reply(OPENAI_TOOL, usage=OPENAI_USAGE), openai_reply(OPENAI_TEXT, usage=OPENAI_USAGE)
    )
    record = await run_provider(LUNA, provider)
    check_answered(record)
    usage = record.usage[0]
    assert (usage.uncached_input_tokens, usage.cache_read_tokens) == (1000, 4000)
    assert (usage.cache_write_30m_tokens, usage.cache_write_5m_tokens) == (7000, None)
    assert (usage.output_tokens, usage.reasoning_tokens) == (100, 60)
    assert (usage.model_id, usage.request_id) == ("gpt-6-luna-2026-10-01", "req_1")
    # (1000 x 0.10 + 4000 x 0.01 + 7000 x 0.125 + 100 x 0.50) / 1M
    assert estimated_cost(usage, PRICES.find(LUNA)) == Decimal("0.001065")

    assert provider.requests[0].url.host == "api.openai.com"
    body = provider.bodies[0]
    assert not body.get("stream")
    assert body["store"] is False
    assert "previous_response_id" not in provider.bodies[1]
    assert body["input"][0]["content"][-1]["prompt_cache_breakpoint"]
    assert "instructions" not in body


async def test_openrouter_route_pins_the_upstream_and_marks_qwen_caches() -> None:
    provider = Provider(
        openrouter_reply(CHAT_TOOL, OPENROUTER_USAGE), openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE)
    )
    record = await run_provider(QWEN, provider)
    check_answered(record)
    usage = record.usage[0]
    assert (usage.uncached_input_tokens, usage.cache_read_tokens) == (39, 10000)
    assert (usage.cache_write_5m_tokens, usage.output_tokens) == (300, 60)
    assert (usage.provider_cost, usage.provider_cost_currency) == (Decimal("0.0000123"), "USD")
    assert (usage.model_id, usage.upstream) == ("qwen/qwen3.6-plus-04-02", "Alibaba")
    assert usage.request_id == "gen-1"

    for body in provider.bodies:
        assert body["provider"] == {
            "only": ["alibaba"],
            "allow_fallbacks": False,
            "require_parameters": True,
        }
        assert body["plugins"] == [{"id": "context-compression", "enabled": False}]
        assert "models" not in body
        assert not body.get("stream")
        assert body["messages"][0]["content"][-1]["cache_control"] == {"type": "ephemeral"}
        assert body["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}


async def test_deepseek_needs_no_cache_markers_and_omitted_writes_stay_unknown() -> None:
    usage = {**OPENROUTER_USAGE, "prompt_tokens_details": {"cached_tokens": 10000}}
    provider = Provider(openrouter_reply(CHAT_TOOL, usage), openrouter_reply(CHAT_TEXT, usage))
    record = await run_provider(DEEPSEEK, provider)
    check_answered(record)
    assert "cache_control" not in str(provider.bodies)
    first = record.usage[0]
    assert (first.uncached_input_tokens, first.cache_write_5m_tokens) == (339, None)
    # Its price has no write charge, so an estimate is still possible.
    assert estimated_cost(first, PRICES.find(DEEPSEEK)) == Decimal("0.0006556")


async def test_byok_cost_includes_the_upstream_bill() -> None:
    usage = OPENROUTER_USAGE | {
        "is_byok": True,
        "cost_details": {"upstream_inference_cost": 0.0001},
    }
    record = await run_provider(QWEN, Provider(openrouter_reply(CHAT_TEXT, usage)))
    assert record.usage[0].provider_cost == Decimal("0.0001123")


async def test_reasoning_is_sent_back_on_the_next_turn() -> None:
    """Reasoning models are rejected, or lose their place, if this goes missing."""
    thinking = {"type": "thinking", "thinking": "hmm", "signature": "sig"}
    provider = Provider(
        anthropic_reply(thinking, ANTHROPIC_TOOL, usage=ANTHROPIC_READ),
        anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ),
    )
    check_answered(await run_provider(HAIKU, provider))
    assert provider.bodies[1]["messages"][1]["content"][0] == thinking

    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}
    provider = Provider(
        openai_reply(reasoning, OPENAI_TOOL, usage=OPENAI_USAGE),
        openai_reply(OPENAI_TEXT, usage=OPENAI_USAGE),
    )
    check_answered(await run_provider(LUNA, provider))
    # Nothing is stored at OpenAI, so the encrypted text must be asked for and returned.
    assert "reasoning.encrypted_content" in provider.bodies[0]["include"]
    (sent,) = [i for i in provider.bodies[1]["input"] if i.get("type") == "reasoning"]
    assert sent["encrypted_content"] == "enc"

    details = [{"type": "reasoning.text", "text": "hmm", "format": "unknown", "index": 0}]
    turn = CHAT_TOOL | {"reasoning": "hmm", "reasoning_details": details}
    for config in (DEEPSEEK, QWEN):
        provider = Provider(
            openrouter_reply(turn, OPENROUTER_USAGE), openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE)
        )
        check_answered(await run_provider(config, provider))
        (assistant,) = [m for m in provider.bodies[1]["messages"] if m["role"] == "assistant"]
        assert assistant["reasoning_details"][0]["text"] == "hmm"


async def test_omitted_usage_fields_give_an_upper_bound_not_the_full_reservation() -> None:
    usage = {
        "input_tokens": 1000,
        "input_tokens_details": {"cached_tokens": 400},
        "output_tokens": 100,
        "total_tokens": 1100,
    }
    ledger = SpendLedger(Decimal(1000))
    provider = Provider(openai_reply(OPENAI_TEXT, usage=usage))
    record = await run_provider(LUNA, provider, ledger=ledger)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.usage[0].cache_write_30m_tokens is None
    assert estimated_cost(record.usage[0], PRICES.find(LUNA)) is None
    # (1000 x 0.125 + 100 x 0.50) / 1M
    assert ledger.total == Decimal("0.000175")


async def test_a_long_requested_wait_is_an_outage() -> None:
    provider = Provider(http_error(429, **{"retry-after": "61"}))
    record = await run_provider(HAIKU, provider)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 1)


@pytest.mark.parametrize(
    ("headers", "default", "wait"),
    [({}, 2.5, 2.5), ({"retry-after-ms": "2500"}, 0, 2.5), ({"retry-after-ms": "2500"}, 9, 2.5)],
)
@pytest.mark.parametrize("status", [429, 503])
async def test_the_wait_for_a_provider_is_not_the_runs_time(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    headers: dict[str, str],
    default: float,
    wait: float,
) -> None:
    monkeypatch.setattr(recorder_module, "_PROVIDER_RETRY_SECONDS", default)
    answer = anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ)
    # The wait alone is longer than the limit.
    record = await run_provider(
        HAIKU, Provider(http_error(status, **headers), answer), run_seconds=2
    )
    assert record.outcome is RunOutcome.COMPLETED
    failed, good = record.usage
    assert wait - 0.05 < (good.started_at - failed.finished_at).total_seconds() < wait + 3
    assert provider_wait_seconds(record) >= wait - 0.05
    assert run_seconds(record) < 2 < (record.finished_at - record.started_at).total_seconds()


async def test_the_clock_runs_on_after_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "_PROVIDER_RETRY_SECONDS", 2)

    class SlowSecond(httpx2.AsyncBaseTransport):
        sent = 0

        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            self.sent += 1
            if self.sent == 1:
                await asyncio.sleep(1)
                return http_error(429)
            await asyncio.sleep(30)
            raise AssertionError

    class SlowProvider(Provider):
        transport = SlowSecond()  # type: ignore[assignment]

    record = await run_provider(HAIKU, SlowProvider(), run_seconds=2)
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    # The second before the wait still counts, or this would be near 3.
    assert 1.8 < run_seconds(record) < 2.7


async def test_a_missing_price_is_caught_before_and_during_a_run() -> None:
    config = QWEN.model_copy(update={"upstream": "other"})
    provider = Provider(openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE))
    record = await run_provider(config, provider)
    assert (record.outcome, provider.requests) == (RunOutcome.INFRASTRUCTURE_ERROR, [])
    async with ProviderModels(transport=provider.transport, environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=stub_gateway_factory(LIMITS),
            spec=stub_spec(),
            limits=LIMITS,
            prices=PRICES,
            ledger=SpendLedger(Decimal(1)),
        )
        loop.preflight(QWEN)
        with pytest.raises(LookupError, match="price"):
            loop.preflight(config)


def http_error(status: int, message: str = "busy", **headers: str) -> httpx2.Response:
    body = {"type": "error", "error": {"type": "api_error", "message": message}}
    return httpx2.Response(status, json=body, headers=headers)


ANSWERS = [
    (HAIKU, anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ)),
    (LUNA, openai_reply(OPENAI_TEXT, usage=OPENAI_USAGE)),
    (QWEN, openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE)),
]


@pytest.mark.parametrize("status", [429, 500, 503, 529])
@pytest.mark.parametrize(("config", "answer"), ANSWERS)
async def test_one_retry_on_a_transient_error(
    config: ModelConfig, answer: httpx2.Response, status: int
) -> None:
    provider = Provider(http_error(status), answer)
    record = await run_provider(config, provider)
    assert record.outcome is RunOutcome.COMPLETED
    failed, good = record.usage
    assert failed.error == f"HTTP {status}: busy"
    assert (failed.uncached_input_tokens, failed.output_tokens, failed.native) == (None, None, {})
    assert good.error is None

    provider = Provider(http_error(status))
    record = await run_provider(config, provider)
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    assert len(provider.requests) == len(record.usage) == 2


async def test_the_retry_is_per_run_and_counts_as_a_model_request() -> None:
    tool, text = (
        anthropic_reply(ANTHROPIC_TOOL, usage=ANTHROPIC_READ),
        anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ),
    )
    record = await run_provider(HAIKU, Provider(http_error(500), tool, http_error(500), text))
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    record = await run_provider(HAIKU, Provider(http_error(500), tool, text), model_requests=2)
    assert record.exhausted_limit is LimitName.MODEL_REQUESTS


async def test_openrouter_error_inside_a_200_is_retried() -> None:
    hidden = httpx2.Response(200, json={"error": {"code": 502, "message": "upstream down"}})
    answer = openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE)
    record = await run_provider(QWEN, Provider(hidden, answer))
    assert record.outcome is RunOutcome.COMPLETED
    assert record.usage[0].error == "HTTP 200: upstream down"


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (400, RunOutcome.MODEL_ERROR),
        (401, RunOutcome.INFRASTRUCTURE_ERROR),
        (404, RunOutcome.INFRASTRUCTURE_ERROR),
    ],
)
async def test_other_errors_are_not_retried(status: int, outcome: RunOutcome) -> None:
    provider = Provider(http_error(status, "bad key sk-test-anthropic"))
    record = await run_provider(HAIKU, provider)
    assert (record.outcome, len(provider.requests)) == (outcome, 1)
    assert "sk-test" not in record.model_dump_json()
    assert record.usage[0].error is not None


async def test_exhausted_quota_is_not_retried() -> None:
    error = {"message": "no credit", "type": "insufficient_quota", "code": "insufficient_quota"}
    provider = Provider(httpx2.Response(429, json={"error": error}))
    record = await run_provider(LUNA, provider)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 1)


def lost(error: Exception) -> Callable[[], httpx2.Response]:
    def reply() -> httpx2.Response:
        raise error

    return reply


DROP = lost(httpx2.ReadError("[SSL: SSLV3_ALERT_BAD_RECORD_MAC] bad record mac"))


async def test_a_second_lost_connection_is_an_outage_with_unknown_usage() -> None:
    ledger = SpendLedger(Decimal(1000))
    provider = Provider(DROP)
    record = await run_provider(LUNA, provider, ledger=ledger)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 2)
    assert len(record.usage) == 2
    for usage in record.usage:
        assert (usage.error or "").startswith("ReadError: ")
        assert usage.output_tokens is None
    # Either may have been billed, so both reservations stand: at least all the output allowed.
    assert ledger.total > 2 * Decimal("0.002")


@pytest.mark.parametrize(("config", "answer"), ANSWERS)
async def test_one_retry_after_a_lost_connection_keeps_its_possible_cost(
    config: ModelConfig, answer: httpx2.Response
) -> None:
    clean, ledger = SpendLedger(Decimal(1000)), SpendLedger(Decimal(1000))
    await run_provider(config, Provider(answer), ledger=clean)
    provider = Provider(DROP, answer)
    record = await run_provider(config, provider, ledger=ledger)
    assert record.outcome is RunOutcome.COMPLETED
    failed, good = record.usage
    assert (failed.error or "").startswith("ReadError: ")
    assert good.error is None
    assert provider.bodies[0] == provider.bodies[1]
    price = PRICES.find(config)
    bound = worst_case(price, body_bytes=len(provider.requests[0].content), max_tokens=4000)
    assert ledger.total == clean.total + bound


async def test_a_reply_lost_part_way_is_retried() -> None:
    class Broken(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"{"
            raise httpx2.RemoteProtocolError("closed early")

    answer = anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ)
    record = await run_provider(
        HAIKU, Provider(lambda: httpx2.Response(200, stream=Broken()), answer)
    )
    assert record.outcome is RunOutcome.COMPLETED
    assert (record.usage[0].error or "").startswith("HTTP 200, response not read. RemoteProtocol")


async def test_the_two_kinds_of_retry_are_separate_and_each_is_per_run() -> None:
    tool, text = (
        anthropic_reply(ANTHROPIC_TOOL, usage=ANTHROPIC_READ),
        anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ),
    )
    record = await run_provider(HAIKU, Provider(http_error(500), DROP, text))
    assert record.outcome is RunOutcome.COMPLETED
    record = await run_provider(HAIKU, Provider(DROP, http_error(500), text))
    assert record.outcome is RunOutcome.COMPLETED
    record = await run_provider(HAIKU, Provider(DROP, tool, DROP, text))
    assert (record.outcome, len(record.usage)) == (RunOutcome.INFRASTRUCTURE_ERROR, 3)


async def test_a_transport_retry_uses_the_model_request_limit() -> None:
    tool, text = (
        anthropic_reply(ANTHROPIC_TOOL, usage=ANTHROPIC_READ),
        anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ),
    )
    record = await run_provider(HAIKU, Provider(DROP, tool, text), model_requests=2)
    assert record.exhausted_limit is LimitName.MODEL_REQUESTS
    # Lost on the last request allowed: the network's fault, not the model's.
    provider = Provider(DROP, text)
    record = await run_provider(HAIKU, provider, model_requests=1)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 1)


async def test_a_transport_retry_cannot_pass_the_spend_ceiling() -> None:
    probe = SpendLedger(Decimal(1000))
    await run_provider(HAIKU, Provider(DROP), ledger=probe)
    ledger = SpendLedger(probe.total * Decimal("0.75"))
    provider = Provider(DROP, anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ))
    record = await run_provider(HAIKU, provider, ledger=ledger)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 1)
    assert "spend ceiling" in (record.error or "")
    assert ledger.total == probe.total / 2


@pytest.mark.parametrize(
    "error", [httpx2.ReadTimeout("slow"), httpx2.LocalProtocolError("ours"), RuntimeError("bug")]
)
async def test_other_transport_failures_are_not_retried(error: Exception) -> None:
    provider = Provider(lost(error))
    record = await run_provider(HAIKU, provider)
    assert (record.outcome, len(provider.requests)) == (RunOutcome.INFRASTRUCTURE_ERROR, 1)


async def test_request_cut_off_by_the_time_limit_is_recorded() -> None:
    class Slow(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(30)
            raise AssertionError

    class SlowProvider(Provider):
        transport = Slow()  # type: ignore[assignment]

    record = await run_provider(HAIKU, SlowProvider(), run_seconds=0.3)
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    assert len(record.usage) == 1
    assert record.usage[0].error
    assert (record.finished_at - record.started_at).total_seconds() < 5


async def test_spend_ceiling_stops_the_request_before_it_is_sent() -> None:
    provider = Provider(anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ))
    ledger = SpendLedger(Decimal("0.0001"))
    record = await run_provider(HAIKU, provider, ledger=ledger)
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    assert "spend ceiling" in (record.error or "")
    assert ledger.reached
    assert provider.requests == []
    assert record.usage == ()


async def test_ledger_settles_at_provider_cost_or_the_estimate() -> None:
    ledger = SpendLedger(Decimal(1000))
    await run_provider(QWEN, Provider(openrouter_reply(CHAT_TEXT, OPENROUTER_USAGE)), ledger=ledger)
    assert ledger.total == Decimal("0.0000123")
    await run_provider(
        HAIKU, Provider(anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ)), ledger=ledger
    )
    assert ledger.total == Decimal("0.0000473")


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"max_tokens": 100_000},
        {"max_tokens": 10, "openrouter_models": ["x"]},
        {"max_tokens": 10, "extra_body": {"provider": {}}},
    ],
)
def test_unsafe_settings_are_refused(settings: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="qwen"):
        check_config(QWEN.model_copy(update={"settings": settings}))


async def test_the_address_and_credentials_ignore_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL"):
        monkeypatch.setenv(name, "https://elsewhere.test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "other")
    provider = Provider(anthropic_reply(ANTHROPIC_TEXT, usage=ANTHROPIC_READ))
    await run_provider(HAIKU, provider)
    (request,) = provider.requests
    assert request.url.host == "api.anthropic.com"
    assert request.headers["authorization"] == "Bearer sk-test-anthropic"


async def test_missing_key_is_reported_by_name() -> None:
    async with ProviderModels(transport=Provider().transport, environ={}) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=stub_gateway_factory(LIMITS),
            spec=stub_spec(),
            limits=LIMITS,
        )
        record = await loop.run(case=CASE, strategy=StubStrategy(), model=HAIKU, attempt=1)
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    assert "ANTHROPIC_API_KEY is not set" in (record.error or "")
