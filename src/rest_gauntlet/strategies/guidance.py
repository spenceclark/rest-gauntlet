"""Turns verified facts into strategy C's skill and strategy D's OpenAPI Overlay.

Both come from the same facts. Neither shows a fact ID, so `Generated` reports separately which
facts went into each.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from rest_gauntlet.contracts import ReducedSpec

from .overlay import Action, Overlay, parameter_target, property_target

NOTE = "x-note"
SEMANTIC_TYPE = "x-semantic-type"

SKILL_HEADER = """\
---
name: inventree-api
description: How the InvenTree API names, links and returns its data.
---

# InvenTree API
"""


@dataclass(frozen=True)
class ParameterPlace:
    operation_id: str
    parameter: str


@dataclass(frozen=True)
class PropertyPlace:
    schema: str
    property: str


@dataclass(frozen=True)
class Annotation:
    place: ParameterPlace | PropertyPlace
    note: str
    semantic_type: str | None = None


@dataclass(frozen=True)
class GuidanceFact:
    id: str
    statement: str
    annotations: tuple[Annotation, ...]


@dataclass(frozen=True)
class Generated:
    skill: str
    overlay: Overlay
    skill_ids: tuple[str, ...]
    overlay_ids: dict[str, tuple[str, ...]]
    """The facts behind each overlay target."""


def generate(facts: Sequence[GuidanceFact], spec: ReducedSpec) -> Generated:
    if bare := [fact.id for fact in facts if not fact.annotations]:
        raise ValueError(f"facts with nowhere to go in the overlay: {', '.join(bare)}")
    paths = {operation.operation_id: operation.path for operation in spec.operations}
    notes: dict[str, list[str]] = {}
    types: dict[str, str] = {}
    ids: dict[str, list[str]] = {}
    for fact in facts:
        for annotation in fact.annotations:
            place = annotation.place
            target = (
                parameter_target(paths[place.operation_id], place.parameter)
                if isinstance(place, ParameterPlace)
                else property_target(place.schema, place.property)
            )
            # Several facts can meet at one place, so notes are collected, never replaced.
            _add(notes, target, _one_line(annotation.note))
            _add(ids, target, fact.id)
            if annotation.semantic_type is not None:
                kind = types.setdefault(target, annotation.semantic_type)
                if kind != annotation.semantic_type:
                    raise ValueError(f"{target} is both {kind} and {annotation.semantic_type}")
    actions = []
    for target in sorted(notes):
        update = {SEMANTIC_TYPE: types[target]} if target in types else {}
        actions.append(Action(target, update | {NOTE: " ".join(notes[target])}))
    return Generated(
        skill="\n".join([SKILL_HEADER, *(f"- {_one_line(f.statement)}" for f in facts)]) + "\n",
        overlay=Overlay(tuple(actions)),
        skill_ids=tuple(fact.id for fact in facts),
        overlay_ids={target: tuple(ids[target]) for target in sorted(ids)},
    )


def _add(found: dict[str, list[str]], target: str, value: str) -> None:
    values = found.setdefault(target, [])
    if value not in values:
        values.append(value)


def _one_line(text: str) -> str:
    return " ".join(text.split())
