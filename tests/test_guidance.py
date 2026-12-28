"""Strategies C and D's generators, on made-up facts."""

import json
from typing import Any

import pytest

from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.guidance import (
    Annotation,
    GuidanceFact,
    ParameterPlace,
    PropertyPlace,
    generate,
)
from rest_gauntlet.strategies.openapi import OpenApiReader
from rest_gauntlet.strategies.overlay import Action, Overlay, parameter_target, property_target

SPEC = load_reduced_spec()
PART = ParameterPlace("part_list", "category")
PK = PropertyPlace("Part", "pk")
FACTS = [
    GuidanceFact(
        "made-up-1",
        "Widgets are  blue:\nalways.",
        (Annotation(PART, "Blue.", "WidgetId"), Annotation(PK, "Blue key.")),
    ),
    GuidanceFact(
        "made-up-2",
        "Gadgets are red.",
        (Annotation(PART, "Red.", "WidgetId"), Annotation(PART, "Blue.")),
    ),
]
PART_TARGET = parameter_target("/api/part/", "category")
PK_TARGET = property_target("Part", "pk")


def without_extensions(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: without_extensions(v) for k, v in node.items() if not k.startswith("x-")}
    return [without_extensions(item) for item in node] if isinstance(node, list) else node


def test_both_outputs_carry_every_fact_but_no_id() -> None:
    made = generate(FACTS, SPEC)
    assert made.skill.endswith("\n- Widgets are blue: always.\n- Gadgets are red.\n")
    assert made.skill_ids == ("made-up-1", "made-up-2")
    assert made.overlay_ids == {
        PK_TARGET: ("made-up-1",),
        PART_TARGET: ("made-up-1", "made-up-2"),
    }
    assert "made-up" not in made.skill + made.overlay.to_yaml()


def test_notes_on_one_place_are_combined() -> None:
    updates = {action.target: action.update for action in generate(FACTS, SPEC).overlay.actions}
    assert updates == {
        PART_TARGET: {"x-semantic-type": "WidgetId", "x-note": "Blue. Red."},
        PK_TARGET: {"x-note": "Blue key."},
    }


def test_applying_the_overlay_only_adds_annotations() -> None:
    overlay = generate(FACTS, SPEC).overlay
    assert Overlay.from_yaml(overlay.to_yaml()) == overlay
    document = overlay.apply(SPEC.document)
    assert document != SPEC.document
    assert without_extensions(document) == SPEC.document
    excerpt = json.dumps(OpenApiReader(document, SPEC.operations).operation_excerpt("part_list"))
    assert '"x-note": "Blue. Red."' in excerpt
    assert '"x-note": "Blue key."' in excerpt


def test_facts_that_cannot_be_used_are_refused() -> None:
    with pytest.raises(ValueError, match="nowhere to go"):
        generate([GuidanceFact("x", "Text.", ())], SPEC)
    clash = GuidanceFact("x", "Text.", (Annotation(PART, "Note.", "GadgetId"),))
    with pytest.raises(ValueError, match="both WidgetId and GadgetId"):
        generate([*FACTS, clash], SPEC)


@pytest.mark.parametrize(
    ("target", "update"),
    [
        (parameter_target("/api/part/", "nope"), {"x-note": "n"}),
        (property_target("Nope", "pk"), {"x-note": "n"}),
        ("$.info", {"x-note": "n"}),
        (PK_TARGET, {"type": "string"}),
    ],
)
def test_the_overlay_refuses_other_changes(target: str, update: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"must match one|cannot set"):
        Overlay((Action(target, update),)).apply(SPEC.document)
