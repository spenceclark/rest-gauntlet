"""The final answer format, shared by the run loop and the evaluators.

Parsing here checks syntax and types only. It never sees the expected answer, so a
FormatError message is safe to send back to the agent for its one format repair.
"""

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any, Literal, NoReturn

from pydantic import Field, JsonValue, TypeAdapter, ValidationError, model_validator

from ._base import Contract


class AnswerKind(StrEnum):
    INTEGER = "integer"
    DECIMAL = "decimal"
    MONEY = "money"
    BOOLEAN = "boolean"
    STRING = "string"
    DATE = "date"


class FieldSpec(Contract):
    name: str = Field(min_length=1)
    kind: AnswerKind
    nullable: bool = False


class ScalarSpec(Contract):
    shape: Literal["scalar"] = "scalar"
    kind: AnswerKind
    note: str | None = Field(default=None, description="Rounding or unit rule shown to the agent")


class ListSpec(Contract):
    """A list of scalars (`kind`) or of records (`fields`)."""

    shape: Literal["list"] = "list"
    kind: AnswerKind | None = None
    fields: tuple[FieldSpec, ...] | None = None
    ordered: bool = False
    note: str | None = Field(default=None, description="Ordering, tie or length rule for the agent")

    @model_validator(mode="after")
    def _one_item_type(self) -> ListSpec:
        if (self.kind is None) == (not self.fields):
            raise ValueError("set exactly one of kind and fields")
        names = [f.name for f in self.fields or ()]
        if len(names) != len(set(names)):
            raise ValueError("field names must be unique")
        return self


AnswerSpec = Annotated[ScalarSpec | ListSpec, Field(discriminator="shape")]


class ClarificationReason(StrEnum):
    AMBIGUOUS_IDENTIFIER = "ambiguous_identifier"
    AMBIGUOUS_TERM = "ambiguous_term"


class UnavailableReason(StrEnum):
    INFORMATION_UNAVAILABLE = "information_unavailable"


class Answered(Contract):
    """`value` is normalised: decimals and money amounts are plain decimal strings."""

    status: Literal["answered"] = "answered"
    value: JsonValue


class NeedsClarification(Contract):
    status: Literal["needs_clarification"] = "needs_clarification"
    reason: ClarificationReason


class Unavailable(Contract):
    status: Literal["unavailable"] = "unavailable"
    reason: UnavailableReason


FinalAnswer = Annotated[Answered | NeedsClarification | Unavailable, Field(discriminator="status")]
_ANSWER: TypeAdapter[Answered | NeedsClarification | Unavailable] = TypeAdapter(FinalAnswer)


class FormatError(ValueError):
    """The final answer has the wrong syntax or types. Safe to show to the agent."""


def _bad_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not a valid number")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("an object repeats a key")
    return result


def _decimal(value: Any, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, int | Decimal | str):
        raise FormatError(f"{where} must be a decimal number")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise FormatError(f"{where} must be a decimal number") from None
    if not number.is_finite() or abs(number.adjusted()) > 50:
        raise FormatError(f"{where} must be a finite decimal number of reasonable size")
    return format(number, "f")


def _scalar(value: Any, kind: AnswerKind, where: str) -> JsonValue:
    match kind:
        case AnswerKind.INTEGER:
            if isinstance(value, bool) or not isinstance(value, int):
                raise FormatError(f"{where} must be an integer")
            return value
        case AnswerKind.BOOLEAN:
            if not isinstance(value, bool):
                raise FormatError(f"{where} must be true or false")
            return value
        case AnswerKind.STRING:
            if not isinstance(value, str):
                raise FormatError(f"{where} must be a string")
            return value
        case AnswerKind.DATE:
            try:
                if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                raise FormatError(f"{where} must be a date written YYYY-MM-DD") from None
            return value
        case AnswerKind.DECIMAL:
            return _decimal(value, where)
        case AnswerKind.MONEY:
            if not isinstance(value, dict) or set(value) != {"amount", "currency"}:
                raise FormatError(f"{where} must be an object with only amount and currency")
            code = value["currency"]
            if not (isinstance(code, str) and len(code) == 3 and code.isascii() and code.isupper()):
                raise FormatError(f"{where}.currency must be a three-letter currency code")
            return {"amount": _decimal(value["amount"], f"{where}.amount"), "currency": code}


def _record(value: Any, fields: tuple[FieldSpec, ...], where: str) -> JsonValue:
    names = [f.name for f in fields]
    if not isinstance(value, dict) or set(value) != set(names):
        raise FormatError(f"{where} must be an object with exactly these keys: {', '.join(names)}")
    return {
        f.name: None
        if value[f.name] is None and f.nullable
        else _scalar(value[f.name], f.kind, f"{where}.{f.name}")
        for f in fields
    }


def _value(value: Any, spec: ScalarSpec | ListSpec) -> JsonValue:
    if isinstance(spec, ScalarSpec):
        return _scalar(value, spec.kind, "value")
    if not isinstance(value, list):
        raise FormatError("value must be a list")
    items: list[JsonValue] = []
    for i, item in enumerate(value):
        where = f"value[{i}]"
        if spec.fields:
            items.append(_record(item, spec.fields, where))
        else:
            assert spec.kind is not None
            items.append(_scalar(item, spec.kind, where))
    return items


def parse_answer(
    text: str, spec: ScalarSpec | ListSpec
) -> Answered | NeedsClarification | Unavailable:
    """Parse the agent's final text. Raises FormatError on any syntax or type problem."""
    try:
        raw = json.loads(
            text,
            parse_float=Decimal,
            parse_constant=_bad_constant,
            object_pairs_hook=_unique_keys,
        )
    except (ValueError, RecursionError) as error:
        raise FormatError(f"The final answer must be one JSON object only: {error}") from None
    if not isinstance(raw, dict):
        raise FormatError("The final answer must be one JSON object")
    if raw.get("status") == "answered":
        if set(raw) != {"status", "value"}:
            raise FormatError("An answered result must have only status and value")
        return Answered(value=_value(raw["value"], spec))
    try:
        return _ANSWER.validate_python(raw)
    except ValidationError:
        raise FormatError("status or reason is missing, unknown or has extra keys") from None


_KIND_TEXT = {
    AnswerKind.INTEGER: "an integer",
    AnswerKind.DECIMAL: "a decimal number",
    AnswerKind.MONEY: 'an object like {"amount": "12.34", "currency": "USD"}',
    AnswerKind.BOOLEAN: "true or false",
    AnswerKind.STRING: "a string",
    AnswerKind.DATE: "a date string written YYYY-MM-DD",
}


_REASON_TEXT: dict[ClarificationReason | UnavailableReason, str] = {
    ClarificationReason.AMBIGUOUS_IDENTIFIER: (
        "a name, number or reference in the question matches more than one record, "
        "and the answer depends on which is meant"
    ),
    ClarificationReason.AMBIGUOUS_TERM: (
        "a word in the question has more than one reasonable meaning, "
        "and the answer depends on which is meant"
    ),
    UnavailableReason.INFORMATION_UNAVAILABLE: (
        "the question is clear, but the API does not hold the information"
    ),
}


def _reasons(kind: type[ClarificationReason | UnavailableReason]) -> list[str]:
    return [f"- {reason}: {_REASON_TEXT[reason]}." for reason in kind]


def describe_answer_format(spec: ScalarSpec | ListSpec) -> str:
    """The answer instructions for a question. Identical for every strategy and model.

    The abstention options appear on every question, so the format never hints that a
    question cannot be answered.
    """
    if isinstance(spec, ScalarSpec):
        value = _KIND_TEXT[spec.kind]
    else:
        if spec.fields:
            item = "objects with exactly these keys: " + "; ".join(
                f"{f.name} ({_KIND_TEXT[f.kind]}{', or null' if f.nullable else ''})"
                for f in spec.fields
            )
        else:
            assert spec.kind is not None
            item = f"items, each {_KIND_TEXT[spec.kind]}"
        order = "Order matters." if spec.ordered else "Order does not matter."
        value = f"a list of {item}. {order}"
    lines = [
        "Reply with one JSON object and nothing else.",
        'If you can answer: {"status": "answered", "value": ...}',
        f"Here value is {value}" + ("" if value.endswith(".") else "."),
    ]
    if spec.note:
        lines.append(spec.note)
    lines += [
        'If the question needs clarification: {"status": "needs_clarification", "reason": ...}',
        "Here reason is one of:",
        *_reasons(ClarificationReason),
        'If the information is not available: {"status": "unavailable", "reason": ...}',
        "Here reason is one of:",
        *_reasons(UnavailableReason),
    ]
    return "\n".join(lines)
