"""The fact register: what strategies C and D are both told about InvenTree."""

import hashlib
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import Field, StringConstraints, model_validator

from rest_gauntlet.contracts._base import Contract

DATA = Path(__file__).parent / "data"
REGISTER_PATH = DATA / "facts.yaml"
LOCK_PATH = DATA / "facts.sha256"

Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
FactId = Annotated[str, StringConstraints(pattern=r"^[a-z]+(-[a-z]+)*$")]
Names = Annotated[tuple[Text, ...], Field(min_length=1)]


class Source(Contract):
    """Where the pinned InvenTree checkout says it. The quote is in the file exactly."""

    path: Text
    quote: Text


class Location(Contract):
    """One place in the reduced spec: a parameter of an operation, or a property of a schema."""

    operation: str | None = None
    parameter: str | None = None
    schema_name: str | None = None
    property: str | None = None

    def find(self, document: Mapping[str, Any]) -> dict[str, Any]:
        """The node at this location. Raises LookupError if it is not in the document."""
        if self.operation is None:
            schema = document["components"]["schemas"][self.schema_name]
            node: dict[str, Any] = schema["properties"][self.property]
            return node
        for path in document["paths"].values():
            if path["get"]["operationId"] == self.operation:
                for parameter in path["get"].get("parameters", []):
                    if parameter.get("name") == self.parameter:
                        found: dict[str, Any] = parameter
                        return found
        raise LookupError(f"{self.operation} has no parameter {self.parameter}")


class Affected(Contract):
    """Fields that a fact is about, and what to say at each of them."""

    operations: Names | None = None
    parameters: Names | None = None
    schema_name: Text | None = Field(default=None, alias="schema")
    properties: Names | None = None
    semantic_type: Text | None = None
    note: Text

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        inputs = (self.operations is not None, self.parameters is not None)
        outputs = (self.schema_name is not None, self.properties is not None)
        if (inputs, outputs) not in (
            ((True, True), (False, False)),
            ((False, False), (True, True)),
        ):
            raise ValueError("give either operations and parameters, or schema and properties")
        return self

    def locations(self) -> Iterator[Location]:
        for operation in self.operations or ():
            for parameter in self.parameters or ():
                yield Location(operation=operation, parameter=parameter)
        for name in self.properties or ():
            yield Location(schema_name=self.schema_name, property=name)


class Fact(Contract):
    id: FactId
    statement: Text
    source: Source
    verification: Text
    affects: Annotated[tuple[Affected, ...], Field(min_length=1)]


class Register(Contract):
    version: int
    inventree_commit: Text
    facts: Annotated[tuple[Fact, ...], Field(min_length=1)]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(fact.id for fact in self.facts)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.ids)) != len(self.facts):
            raise ValueError("two facts have the same ID")
        types: dict[Location, str] = {}
        for fact in self.facts:
            for affected in fact.affects:
                for location in affected.locations():
                    kind = affected.semantic_type
                    if kind and types.setdefault(location, kind) != kind:
                        raise ValueError(f"{location} has two semantic types")
        return self


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_facts() -> Register:
    """Read the locked register. Fails if it was edited without being locked again."""
    raw = REGISTER_PATH.read_bytes()
    if digest(raw) != LOCK_PATH.read_text().strip():
        raise ValueError(f"{REGISTER_PATH.name} does not match {LOCK_PATH.name}")
    return Register.model_validate(yaml.safe_load(raw))


def check_parity(register: Register, skill: Iterable[str], overlay: Iterable[str]) -> None:
    """Fails unless C's skill and D's overlay each carry every fact in the register."""
    for name, ids in (("skill", set(skill)), ("overlay", set(overlay))):
        if ids != set(register.ids):
            wrong = sorted(ids ^ set(register.ids))
            raise ValueError(f"the {name} and the register differ on: {', '.join(wrong)}")
