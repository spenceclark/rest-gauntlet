import pytest
from pydantic import JsonValue

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    ClarificationReason,
    FieldSpec,
    FormatError,
    ListSpec,
    NeedsClarification,
    ScalarSpec,
    UnavailableReason,
    describe_answer_format,
    parse_answer,
)


def scalar(kind: AnswerKind) -> ScalarSpec:
    return ScalarSpec(kind=kind)


RECORDS = ListSpec(
    fields=(
        FieldSpec(name="id", kind=AnswerKind.INTEGER),
        FieldSpec(name="due", kind=AnswerKind.DATE, nullable=True),
    )
)


@pytest.mark.parametrize(
    ("kind", "raw", "expected"),
    [
        (AnswerKind.INTEGER, "0", 0),
        (AnswerKind.DECIMAL, "0.10", "0.10"),
        (AnswerKind.DECIMAL, '"1e3"', "1000"),
        (AnswerKind.BOOLEAN, "false", False),
        (AnswerKind.STRING, '""', ""),
        (AnswerKind.DATE, '"2026-02-28"', "2026-02-28"),
        (
            AnswerKind.MONEY,
            '{"amount": 1234567890.123456789, "currency": "USD"}',
            {"amount": "1234567890.123456789", "currency": "USD"},
        ),
    ],
)
def test_scalar_values_are_normalised_without_float_loss(
    kind: AnswerKind, raw: str, expected: JsonValue
) -> None:
    text = f'{{"status": "answered", "value": {raw}}}'
    assert parse_answer(text, scalar(kind)) == Answered(value=expected)


@pytest.mark.parametrize(
    ("kind", "raw"),
    [
        (AnswerKind.INTEGER, "true"),
        (AnswerKind.INTEGER, "3.0"),
        (AnswerKind.INTEGER, '"3"'),
        (AnswerKind.INTEGER, "null"),
        (AnswerKind.DECIMAL, "NaN"),
        (AnswerKind.DECIMAL, '"Infinity"'),
        (AnswerKind.DECIMAL, "1e999999"),
        (AnswerKind.DECIMAL, "true"),
        (AnswerKind.BOOLEAN, "0"),
        (AnswerKind.DATE, '"2026-02-30"'),
        (AnswerKind.DATE, '"20260228"'),
        (AnswerKind.MONEY, "12.5"),
        (AnswerKind.MONEY, '{"amount": 12.5, "currency": "usd"}'),
        (AnswerKind.MONEY, '{"amount": 12.5}'),
    ],
)
def test_wrong_types_are_format_errors(kind: AnswerKind, raw: str) -> None:
    with pytest.raises(FormatError):
        parse_answer(f'{{"status": "answered", "value": {raw}}}', scalar(kind))


def test_lists_keep_order_and_duplicates() -> None:
    text = '{"status": "answered", "value": [2, 1, 2]}'
    answer = parse_answer(text, ListSpec(kind=AnswerKind.INTEGER))
    assert isinstance(answer, Answered)
    assert answer.value == [2, 1, 2]


def test_empty_list_is_a_valid_answer() -> None:
    answer = parse_answer('{"status": "answered", "value": []}', RECORDS)
    assert isinstance(answer, Answered)
    assert answer.value == []


def test_records_need_exact_keys_and_allow_declared_nulls() -> None:
    answer = parse_answer('{"status":"answered","value":[{"id":1,"due":null}]}', RECORDS)
    assert isinstance(answer, Answered)
    assert answer.value == [{"id": 1, "due": None}]
    for item in ('{"id": 1}', '{"id": 1, "due": null, "x": 1}', '{"id": null, "due": null}'):
        with pytest.raises(FormatError):
            parse_answer(f'{{"status": "answered", "value": [{item}]}}', RECORDS)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "12",
        "The answer is 12",
        '```json\n{"status": "answered", "value": 12}\n```',
        '{"status": "answered"}',
        '{"status": "answered", "value": 1, "note": "x"}',
        '{"status": "answered", "value": 1, "value": 2}',
        '{"status": "needs_clarification"}',
        '{"status": "needs_clarification", "reason": "other"}',
        '{"status": "unavailable", "reason": "ambiguous_identifier"}',
        '{"status": ["answered"], "value": 1}',
        "[" * 200_000,
    ],
)
def test_bad_shapes_are_format_errors(text: str) -> None:
    with pytest.raises(FormatError):
        parse_answer(text, scalar(AnswerKind.INTEGER))


def test_abstention_parses() -> None:
    text = '{"status": "needs_clarification", "reason": "ambiguous_identifier"}'
    assert isinstance(parse_answer(text, scalar(AnswerKind.INTEGER)), NeedsClarification)


def test_every_question_lists_the_same_abstention_options() -> None:
    marker = "If the question needs clarification"
    first = describe_answer_format(scalar(AnswerKind.INTEGER))
    second = describe_answer_format(RECORDS)
    assert first[first.index(marker) :] == second[second.index(marker) :]
    for reason in (*ClarificationReason, *UnavailableReason):
        assert f"\n- {reason}: " in first


def test_list_spec_needs_exactly_one_item_type() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        ListSpec()
    with pytest.raises(ValueError, match="exactly one"):
        ListSpec(kind=AnswerKind.INTEGER, fields=RECORDS.fields)
