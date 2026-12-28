from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from rest_gauntlet.contracts import (
    AnswerKind,
    Case,
    Category,
    Family,
    Limits,
    ModelConfig,
    Route,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
    UsageRecord,
)

ROOT = Path(__file__).parents[1]
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def test_limits_match_the_spec_except_run_seconds_and_tool_calls() -> None:
    limits = Limits.load(ROOT / "config/limits.toml")
    assert limits.run_seconds == 240
    assert limits.model_requests == 32
    assert limits.tool_calls == 80
    assert limits.target_requests == 100
    assert limits.target_seconds == 30
    assert limits.target_request_seconds == 5
    assert limits.target_parallel == 4


def test_limits_reject_unknown_fields(tmp_path: Path) -> None:
    path = tmp_path / "limits.toml"
    path.write_text((ROOT / "config/limits.toml").read_text(encoding="utf-8") + "\nextra = 1\n")
    with pytest.raises(ValidationError):
        Limits.load(path)


def test_prompt_hides_everything_but_the_question_and_format() -> None:
    case = Case(
        id="secret-id",
        split=Split.DEV,
        category=Category.UNANSWERABLE,
        template_id="secret-template",
        question="How many?",
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )
    prompt = case.prompt()
    assert prompt.startswith("How many?")
    assert "secret" not in prompt
    assert Category.UNANSWERABLE not in prompt


def test_openrouter_models_must_pin_an_upstream() -> None:
    with pytest.raises(ValidationError):
        ModelConfig(key="q", family=Family.QWEN, route=Route.OPENROUTER, model_id="q")
    with pytest.raises(ValidationError):
        ModelConfig(key="g", family=Family.GPT, route=Route.OPENAI, model_id="g", upstream="x")


def test_usage_keeps_unknowns_and_exact_cost() -> None:
    usage = UsageRecord(
        route="openrouter",
        model_id="m",
        started_at=NOW,
        finished_at=NOW,
        cache_read_tokens=0,
        provider_cost=Decimal("0.0000012"),
        provider_cost_currency="USD",
    )
    again = UsageRecord.model_validate_json(usage.model_dump_json())
    assert again == usage
    assert again.cache_read_tokens == 0
    assert again.uncached_input_tokens is None


def test_reasoning_cannot_exceed_output() -> None:
    with pytest.raises(ValidationError):
        UsageRecord(
            route="openai",
            model_id="m",
            started_at=NOW,
            finished_at=NOW,
            output_tokens=1,
            reasoning_tokens=2,
        )


def test_run_record_ties_answer_and_limit_to_outcome() -> None:
    key = RunKey(case_id="c", strategy=StrategyId.A, model="m", attempt=1)
    for outcome in (RunOutcome.COMPLETED, RunOutcome.BUDGET_EXCEEDED):
        with pytest.raises(ValidationError):
            RunRecord(
                record_id="r",
                key=key,
                started_at=NOW,
                finished_at=NOW,
                outcome=outcome,
                limits_sha256="x",
                spec_sha256="x",
            )
