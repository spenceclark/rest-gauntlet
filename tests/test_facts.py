import json
import re

import pytest
import yaml
from pydantic import ValidationError

from rest_gauntlet.facts import Register, check_parity, load_facts, register
from rest_gauntlet.spec import load_reduced_spec

REGISTER = load_facts()
DOCUMENT = load_reduced_spec().document


def test_every_fact_has_a_source_and_a_behaviour_test() -> None:
    from test_facts_live import PROBES

    assert set(PROBES) == set(REGISTER.ids)
    assert all(fact.source.quote and fact.verification for fact in REGISTER.facts)


@pytest.mark.parametrize("fact", REGISTER.facts, ids=lambda fact: fact.id)
def test_every_affected_field_is_in_the_reduced_spec(fact: register.Fact) -> None:
    for affected in fact.affects:
        for location in affected.locations():
            # Beside a bare reference, OpenAPI 3.0 ignores other keys.
            assert "$ref" not in location.find(DOCUMENT)


def test_wording_stands_alone() -> None:
    for fact in REGISTER.facts:
        for text in (fact.statement, *(affected.note for affected in fact.affects)):
            assert text.endswith(".")
            assert not any(
                re.search(rf"\b{other}\b", text) for other in REGISTER.ids if "-" in other
            )


def test_named_fields_exist() -> None:
    """Every name in backticks is a parameter or property somewhere in the reduced spec."""
    known = set(re.findall(r'"(?:name)":"([^"]+)"', load_reduced_spec().compact_json))
    known |= {"count", "results", "null", "_before", "_after", "false", "true"}
    for schema in DOCUMENT["components"]["schemas"].values():
        known |= set(schema.get("properties", {}))
    for fact in REGISTER.facts:
        for text in (fact.statement, *(affected.note for affected in fact.affects)):
            for name in re.findall(r"`([^`]+)`", text):
                assert name.split("=")[0] in known, (fact.id, name)


def test_an_unlocked_edit_is_refused(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    edited = tmp_path / "facts.yaml"
    edited.write_bytes(register.REGISTER_PATH.read_bytes() + b"# edited\n")
    monkeypatch.setattr(register, "REGISTER_PATH", edited)
    with pytest.raises(ValueError, match="does not match"):
        load_facts()


def test_parity_needs_every_fact_in_both() -> None:
    check_parity(REGISTER, REGISTER.ids, reversed(REGISTER.ids))
    with pytest.raises(ValueError, match=f"overlay.*{REGISTER.ids[0]}"):
        check_parity(REGISTER, REGISTER.ids, REGISTER.ids[1:])
    with pytest.raises(ValueError, match=r"skill.*invented"):
        check_parity(REGISTER, [*REGISTER.ids, "invented"], REGISTER.ids)


def _register(**affected: object) -> str:
    fact = {
        "statement": "A.",
        "source": {"path": "a", "quote": "b"},
        "verification": "V.",
        "affects": [{"note": "N.", **affected}],
    }
    facts = [{"id": "one", **fact}, {"id": "two", **fact}]
    return json.dumps({"version": 1, "inventree_commit": "c", "facts": facts})


def test_an_entry_names_one_kind_of_field() -> None:
    Register.model_validate(yaml.safe_load(_register(schema="Part", properties=["name"])))
    for wrong in (
        {},
        {"schema": "Part"},
        {"operations": ["part_list"]},
        {"operations": ["part_list"], "properties": ["name"]},
        {"operations": ["a"], "parameters": ["b"], "schema": "Part", "properties": ["name"]},
    ):
        with pytest.raises(ValidationError, match="give either"):
            Register.model_validate_json(_register(**wrong))


def test_a_field_has_one_semantic_type() -> None:
    raw = json.loads(_register(schema="Part", properties=["pk"], semantic_type="A"))
    raw["facts"][1]["affects"][0]["semantic_type"] = "B"
    with pytest.raises(ValidationError, match="two semantic types"):
        Register.model_validate(raw)
