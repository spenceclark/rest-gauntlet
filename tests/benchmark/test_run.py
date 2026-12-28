"""The commands' own logic, over the stub API and replayed provider responses."""

import asyncio
import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from runner.helpers import CASE, GOOD, KEYS, LIMITS, STOCK, FixedModel, scripted

from rest_gauntlet.benchmark import run as run_module
from rest_gauntlet.benchmark import setup
from rest_gauntlet.benchmark.run import STOP_FILE, Plan, run_plan
from rest_gauntlet.benchmark.setup import (
    ROOT,
    choose,
    code_digest,
    load_models,
    load_strategies,
)
from rest_gauntlet.contracts import RunRecord, StrategyId
from rest_gauntlet.evaluation.regrade import read_records
from rest_gauntlet.runner import ModelFactory, PriceTable, ProviderModels, StopReason
from rest_gauntlet.stubs import StubStrategy, scripted_model, stub_gateway_factory, stub_spec

MODELS = load_models(ROOT / "config/models.toml")
PRICES = PriceTable.load(ROOT / "config/prices.toml")
DEEPSEEK = "deepseek-v4.1-flash"


def plan(questions: int = 2, **changes: object) -> Plan:
    values: dict[str, object] = {
        "cases": [CASE.model_copy(update={"id": f"q{i}"}) for i in range(questions)],
        "strategies": {StrategyId.A: StubStrategy()},
        "models": {DEEPSEEK: MODELS[DEEPSEEK]},
        "prices": PRICES,
        "limits": LIMITS,
        "spec": stub_spec(),
        "attempts": 2,
        "seed": 1,
        "concurrency": 1,
    }
    return Plan(**{**values, **changes})  # type: ignore[arg-type]


async def go(
    wanted: Plan, directory: Path, models: ModelFactory | None = None, ceiling: str = "1"
) -> tuple[StopReason, list[str]]:
    said: list[str] = []
    reason = await run_plan(
        wanted,
        directory,
        models=models or scripted([STOCK, GOOD]),
        gateways=stub_gateway_factory(LIMITS),
        ceiling=Decimal(ceiling),
        say=said.append,
    )
    return reason, said


def records(directory: Path) -> list[RunRecord]:
    return read_records([directory / "records.jsonl"])


def test_every_listed_model_has_valid_settings_and_one_price() -> None:
    checker = ProviderModels(environ=KEYS)
    for model in MODELS.values():
        checker.check(model)
        PRICES.find(model)


async def test_a_stop_file_ends_the_schedule_and_the_same_plan_resumes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_module, "_STOP_POLL_SECONDS", 0.001)

    class StopsDuringFirstRun(FixedModel):
        def __call__(self, config, recorder):  # type: ignore[no-untyped-def]
            (tmp_path / STOP_FILE).touch()
            return super().__call__(config, recorder)

    slow = plan(strategies={StrategyId.A: _Slow()})
    model = StopsDuringFirstRun(scripted_model([STOCK, GOOD]))
    reason, _ = await go(slow, tmp_path, model)
    assert reason is StopReason.REQUESTED
    first = records(tmp_path)
    assert 0 < len(first) < 4
    assert not (tmp_path / STOP_FILE).exists()

    reason, said = await go(slow, tmp_path, FixedModel(scripted_model([GOOD])))
    assert reason is StopReason.FINISHED
    assert said[0].startswith(f"{4 - len(first)} runs to do, 4 in the schedule")
    assert len({record.key for record in records(tmp_path)}) == len(records(tmp_path)) == 4
    starts = [json.loads(line) for line in (tmp_path / "starts.jsonl").read_text().splitlines()]
    assert [entry["event"] for entry in starts] == ["started", "stopped"] * 2

    reason, said = await go(slow, tmp_path)
    assert (reason, said[0][:12]) == (StopReason.FINISHED, "0 runs to do")


class _Slow(StubStrategy):
    """Leaves time for the stop file to be seen."""

    def open(self, context):  # type: ignore[no-untyped-def]
        inner = super().open(context)

        class Opened:
            async def __aenter__(self):  # type: ignore[no-untyped-def]
                await asyncio.sleep(0.05)
                return await inner.__aenter__()

            async def __aexit__(self, *error):  # type: ignore[no-untyped-def]
                return await inner.__aexit__(*error)

        return Opened()


async def test_resume_names_what_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await go(plan(), tmp_path)
    changed = MODELS[DEEPSEEK].model_copy(update={"settings": {"max_tokens": 1}})
    with pytest.raises(ValueError, match=f"these changed: model {DEEPSEEK}$"):
        await go(plan(models={DEEPSEEK: changed}), tmp_path)
    with pytest.raises(ValueError, match=r"these changed: concurrency$"):
        await go(plan(concurrency=2), tmp_path)
    reworded = [case.model_copy(update={"question": "Other?"}) for case in plan().cases]
    with pytest.raises(ValueError, match=r"these changed: cases$"):
        await go(plan(cases=reworded), tmp_path)
    labels = tmp_path / "labels.yaml"
    labels.write_text("relevant: []")
    monkeypatch.setattr(setup, "LABELS", labels)
    with pytest.raises(ValueError, match=r"these changed: operation labels$"):
        await go(plan(), tmp_path)


async def test_a_strategy_that_cannot_open_stops_before_any_run(tmp_path: Path) -> None:
    class Unbuilt(StubStrategy):
        def open(self, context):  # type: ignore[no-untyped-def]
            raise RuntimeError("not built")

    with pytest.raises(RuntimeError, match="not built"):
        await go(plan(strategies={StrategyId.A: Unbuilt()}), tmp_path)
    assert not (tmp_path / "records.jsonl").exists()
    assert not (tmp_path / "starts.jsonl").exists()


def test_the_code_digest_sees_uncommitted_behaviour_but_not_reports(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("runner/loop.py", "analysis/report.py"):
        path = tmp_path / "src/rest_gauntlet" / name
        path.parent.mkdir(parents=True)
        path.write_text("1")
    before = code_digest(tmp_path)
    (tmp_path / "src/rest_gauntlet/analysis/report.py").write_text("2")
    assert code_digest(tmp_path) == before
    (tmp_path / "src/rest_gauntlet/runner/loop.py").write_text("2")
    changed = code_digest(tmp_path)
    assert changed != before
    (tmp_path / "src/rest_gauntlet/runner/new.py").write_text("")
    assert code_digest(tmp_path) != changed


def test_strategies_load_by_id_and_a_missing_name_is_explained() -> None:
    loaded = load_strategies(StrategyId)
    assert [strategy.id for strategy in loaded.values()] == list(StrategyId)
    with pytest.raises(LookupError, match=r"no model x\. There is: a, b"):
        choose("model", {"a": 1, "b": 2}, ["a", "x"])
