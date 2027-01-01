"""The commands from end to end, with the fixture, providers and legacy contract replaced."""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from runner.helpers import ANTHROPIC_TEXT, KEYS, anthropic_reply
from scripted_agent import USAGE

from rest_gauntlet.contracts import Split, StrategyId
from rest_gauntlet.legacy import fixture, run_freeze, run_plan, runs
from rest_gauntlet.legacy.__main__ import main
from rest_gauntlet.legacy.run_cases import PUBLISHED
from rest_gauntlet.legacy.run_status import tool_parameters, unknown_arguments
from rest_gauntlet.runner import ProviderModels
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.generated_tools import GeneratedTools, _server
from rest_gauntlet.stubs import stub_spec

from .helpers import RECORDS, SPECS, FakeCopies, Provider, go, paired_cases, plan, recorded

MODEL = "haiku-5.5"


@pytest.fixture
def provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Provider:
    provider = Provider()

    def models(transport: httpx2.AsyncBaseTransport | None = None) -> ProviderModels:
        return ProviderModels(transport=httpx2.MockTransport(provider), environ=KEYS)

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(run_plan, "study_code_digest", lambda: "code")
    monkeypatch.setattr(runs, "HOME", tmp_path)
    monkeypatch.setattr(runs, "ProviderModels", models)
    monkeypatch.setattr(runs, "FixtureCopies", FakeCopies)
    monkeypatch.setattr(runs, "load_specs", lambda: SPECS)
    monkeypatch.setattr(runs, "records_digests", lambda: RECORDS)
    monkeypatch.setattr(
        runs,
        "load_study_strategies",
        lambda ids: dict.fromkeys(ids, plan().strategies[StrategyId.E]),
    )
    return provider


def question_file(path: Path, split: Split) -> str:
    rows = [paired.model_dump(mode="json") for paired in paired_cases(2, split)]
    path.write_text(json.dumps({"cases": rows}), encoding="utf-8")
    return str(path)


def test_a_pilot_a_freeze_and_a_sealed_run(
    tmp_path: Path,
    provider: Provider,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dev = question_file(tmp_path / "dev.yaml", Split.DEV)
    sealed = question_file(tmp_path / "sealed.yaml", Split.SCORED)
    assert main(["pilot", "pilot-1", "--cases", dev, "--models", MODEL]) == 0
    assert len(recorded(tmp_path)) == 16
    assert main(["pilot", "pilot-1", "--status"]) == 0
    assert "16 of 16 runs recorded" in capsys.readouterr().out
    assert main(["pilot", "pilot-1", "--cases", dev, "--exposure"]) == 0
    assert "| pair-1-control | enterprise | 1 |" in capsys.readouterr().out

    with pytest.raises(ValueError, match="not frozen"):
        main(["run", "scored", "--cases", sealed])
    review = tmp_path / "review.md"
    review.write_text("looked")
    monkeypatch.setattr(run_freeze, "ANALYSIS_PLAN", review)
    monkeypatch.setattr(
        run_freeze, "git", lambda *args, **_: "" if args[0] == "status" else "abc\n"
    )
    options = ["--models", MODEL, "--sealed-sha256", "a" * 64, "--review", str(review)]
    assert main(["freeze", "scored", "--cases", sealed, *options, "--from", "pilot-1"]) == 0
    capsys.readouterr()
    # The freeze says how many attempts, and which model.
    assert main(["run", "scored", "--cases", sealed]) == 0
    assert len(recorded(tmp_path, "scored")) == 48
    assert "pair-" not in capsys.readouterr().out


def test_the_replay_takes_part_1s_file(tmp_path: Path, provider: Provider) -> None:
    command = ["pilot", "replay", "--cases", str(PUBLISHED), "--case", "s02"]
    assert main([*command, "--models", MODEL]) == 0
    assert {key.run.case_id for key in recorded(tmp_path, "replay")} == {"s02"}
    assert provider.requests > 0


def test_preflight_reports_each_profile(
    tmp_path: Path, provider: Provider, capsys: pytest.CaptureFixture[str]
) -> None:
    dev = question_file(tmp_path / "dev.yaml", Split.DEV)
    command = ["pilot", "preflight-1", "--preflight", "--cases", dev, "--case", "pair-0-focal"]
    assert main([*command, "--models", MODEL]) == 0
    assert capsys.readouterr().out.count(f"| {MODEL} | E | supported |") == 4


def test_ci_cannot_start_a_paid_run(
    tmp_path: Path, provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CI", "true")
    with pytest.raises(SystemExit, match="CI"):
        main(["pilot", "x", "--cases", question_file(tmp_path / "dev.yaml", Split.DEV)])
    assert provider.requests == 0


def test_the_modified_records_must_be_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fixture, "LOCK", tmp_path / "missing.json")
    with pytest.raises(RuntimeError, match="modified records are not known"):
        run_plan.records_digests()
    (tmp_path / "missing.json").write_text('{"changed_tables": {"part_part": "1 x"}}')
    assert len(set(run_plan.records_digests().values())) == 2


async def test_generated_tools_drop_an_unknown_argument_and_it_is_counted(tmp_path: Path) -> None:
    class WrongName(Provider):
        async def __call__(self, request: httpx2.Request) -> httpx2.Response:
            await super().__call__(request)
            call: dict[str, Any] = {"type": "tool_use", "id": "toolu_1", "name": "stock_list"}
            call["input"] = {"part": 1, "customer": 4}
            answers = len(json.loads(request.content)["messages"]) > 1
            return anthropic_reply(ANTHROPIC_TEXT if answers else call, usage=USAGE)

    wanted = plan(pairs=1, strategies={StrategyId.E: GeneratedTools()})
    await go(wanted, tmp_path, WrongName())
    records = [record for (record,) in recorded(tmp_path).values()]
    assert len(records) == 16
    assert {event.query for record in records for event in record.gateway_events} == {"part=1"}
    assert unknown_arguments(records, stub_spec()) == len(records)


async def test_the_expected_arguments_are_those_of_all_150_real_tools() -> None:
    spec = load_reduced_spec()
    async with httpx2.AsyncClient(base_url="http://gateway") as client:
        tools = await _server(spec, client).list_tools()
    assert len(tools) == 150
    assert tool_parameters(spec) == {
        tool.name: set(tool.parameters.get("properties", {})) for tool in tools
    }
