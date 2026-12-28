"""Records made by the real run loop from replayed provider replies, not by hand.

This pins what the analysis reads out of a record to what the runner writes into it.
"""

from collections.abc import Sequence
from decimal import Decimal

import httpx2
import pytest
from runner.helpers import (
    ANTHROPIC_TEXT,
    CASE,
    CHAT_TEXT,
    HAIKU,
    LIMITS,
    PRICES,
    QWEN,
    Provider,
    anthropic_reply,
    openrouter_reply,
    run_provider,
)

import rest_gauntlet.runner.recorder as recorder_module
from rest_gauntlet.analysis.data import ModelTable, build_study
from rest_gauntlet.analysis.measures import Cell, build_cells
from rest_gauntlet.analysis.report import markdown
from rest_gauntlet.contracts import (
    Answered,
    CaseKey,
    ModelConfig,
    ReferenceRequest,
    RunOutcome,
    RunRecord,
)
from rest_gauntlet.evaluation.regrade import regrade
from rest_gauntlet.runner import Manifest, SpendLedger

KEY = CaseKey(
    case_id=CASE.id,
    expected=Answered(value=12),
    sql="select 12",
    reference_requests=(ReferenceRequest(path="/api/stock/"),),
)
CLAUDE_USAGE = {
    "input_tokens": 1000,
    "cache_read_input_tokens": 10_000,
    "cache_creation_input_tokens": 0,
    "output_tokens": 100,
}
CHAT_USAGE = {
    "prompt_tokens": 1000,
    "completion_tokens": 100,
    "prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
    "cost": 0.5,
    "is_byok": False,
}


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "_RETRY_SECONDS", 0)
    monkeypatch.setattr(recorder_module, "_PROVIDER_RETRY_SECONDS", 0)


def busy(status: int = 429) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"type": "error", "message": "busy"}})


def analyse(model: ModelConfig, records: Sequence[RunRecord]) -> tuple[Cell, str]:
    study = build_study(
        manifests=[Manifest(seed=1, inputs={}, schedule=(records[0].key,))],
        records=records,
        grades=regrade([CASE], [KEY], records),
        cases=[CASE],
        models=ModelTable(model=(model,)),
        prices=PRICES,
    )
    [cell] = build_cells(study)
    return cell, markdown(study, [cell], [], LIMITS)


@pytest.mark.parametrize("status", [429, 500, 529])
async def test_a_refused_request_is_free_and_the_cost_matches_the_ledger(status: int) -> None:
    ledger = SpendLedger(Decimal(1000))
    provider = Provider(busy(status), anthropic_reply(ANTHROPIC_TEXT, usage=CLAUDE_USAGE))
    record = await run_provider(HAIKU, provider, ledger=ledger)
    cell, _ = analyse(HAIKU, [record])
    assert len(record.usage) == 2
    assert cell.loads[0].model_requests == 2
    assert cell.passes == 1
    assert cell.spend.complete
    assert cell.spend.known == ledger.total == Decimal("0.00025")
    assert cell.provider_cost.requests == 0


async def test_the_provider_charge_is_used_when_returned_names_differ() -> None:
    ledger = SpendLedger(Decimal(1000))
    provider = Provider(openrouter_reply(CHAT_TEXT, CHAT_USAGE))
    record = await run_provider(QWEN, provider, ledger=ledger)
    [usage] = record.usage
    assert (usage.model_id, usage.upstream) != (QWEN.model_id, QWEN.upstream)
    cell, report = analyse(QWEN, [record])
    assert cell.provider_cost.known == cell.spend.known == ledger.total == Decimal("0.5")
    assert cell.estimated_cost.known == Decimal("0.0006")
    assert f"{usage.model_id} via {usage.upstream} (1)" in report


async def test_a_lost_connection_leaves_the_cost_unknown() -> None:
    def drop() -> httpx2.Response:
        raise httpx2.ReadError("reset")

    lost = await run_provider(HAIKU, Provider(drop))
    assert lost.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    good = await run_provider(HAIKU, Provider(anthropic_reply(ANTHROPIC_TEXT, usage=CLAUDE_USAGE)))
    cell, report = analyse(HAIKU, [lost, good.model_copy(update={"replaces": lost.record_id})])
    assert (cell.scored, cell.replaced) == (1, 1)
    assert not cell.spend.complete
    assert not cell.outage_spend.requests
    assert "≥ 0.000250" in report


async def test_the_two_kinds_of_retry_are_counted_apart() -> None:
    def drop() -> httpx2.Response:
        raise httpx2.ReadError("reset")

    good = anthropic_reply(ANTHROPIC_TEXT, usage=CLAUDE_USAGE)
    both = await run_provider(HAIKU, Provider(drop, busy(503), good))
    cell, report = analyse(HAIKU, [both])
    assert (cell.passes, cell.provider_retries, cell.transport_retries) == (1, 1, 1)
    assert not cell.spend.complete
    assert "retried after a provider error: 1." in report
    assert "retried after a lost connection: 1." in report

    # Only the wait after the provider error is left out of the run's time.
    [_, refused, last] = both.usage
    waited = (last.started_at - refused.finished_at).total_seconds()
    elapsed = (both.finished_at - both.started_at).total_seconds()
    assert cell.provider_wait_seconds == pytest.approx(waited)
    assert cell.loads[0].run_seconds == pytest.approx(elapsed - waited)
    assert "Seconds waited" in report

    # The last request of an outage was not retried.
    outage = await run_provider(HAIKU, Provider(drop))
    cell, _ = analyse(HAIKU, [outage])
    assert (cell.outages, cell.provider_retries, cell.transport_retries) == (1, 0, 1)
