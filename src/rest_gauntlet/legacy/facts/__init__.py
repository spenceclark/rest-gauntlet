"""Part 2's fact register, and strategies C and D on it. See docs/legacy-facts.md.

Both are strategy B plus the same facts: C as a skill in its instructions, D as annotations on the
legacy OpenAPI document. Part 1's facts describe the original names, so none of its files are used.
"""

import json
from pathlib import Path

import yaml

from rest_gauntlet.contracts import StrategyId
from rest_gauntlet.facts import Register
from rest_gauntlet.facts.register import digest
from rest_gauntlet.strategies.discovery import DiscoveryStrategy
from rest_gauntlet.strategies.domain import _guidance
from rest_gauntlet.strategies.guidance import Generated, generate
from rest_gauntlet.strategies.overlay import Overlay

from ..contract import load_contract_spec
from ..profiles import ApiContract

DATA = Path(__file__).parent / "data"
REGISTER_PATH = DATA / "facts.yaml"
LOCK_PATH = DATA / "facts.sha256"
SKILL_PATH = DATA / "SKILL.md"
OVERLAY_PATH = DATA / "overlay.yaml"
FACT_MAP_PATH = DATA / "fact-map.json"


def skill_strategy() -> DiscoveryStrategy:
    """Strategy C: the skill is always in the prompt."""
    return DiscoveryStrategy(StrategyId.C, guidance=SKILL_PATH.read_text(encoding="utf-8"))


def overlay_strategy() -> DiscoveryStrategy:
    """Strategy D: operation and schema lookups show the annotations."""
    overlay = Overlay.from_yaml(OVERLAY_PATH.read_text(encoding="utf-8"))
    enriched = overlay.apply(load_contract_spec(ApiContract.LEGACY).document)
    return DiscoveryStrategy(StrategyId.D, lookup_document=enriched)


def load_facts() -> Register:
    """Read the locked register. Fails if it was edited without being locked again."""
    raw = REGISTER_PATH.read_bytes()
    if digest(raw) != LOCK_PATH.read_text().strip():
        raise ValueError(f"{REGISTER_PATH.name} does not match {LOCK_PATH.name}")
    return parse(raw)


def parse(raw: bytes) -> Register:
    return Register.model_validate(yaml.safe_load(raw))


def outputs(register: Register) -> dict[Path, bytes]:
    """The files that C and D read, made from one register."""
    made = build(register)
    fact_map = {"skill": made.skill_ids, "overlay": made.overlay_ids}
    return {
        SKILL_PATH: made.skill.encode(),
        OVERLAY_PATH: made.overlay.to_yaml().encode(),
        FACT_MAP_PATH: (json.dumps(fact_map, indent=2) + "\n").encode(),
    }


def build(register: Register) -> Generated:
    facts = [_guidance(fact) for fact in register.facts]
    return generate(facts, load_contract_spec(ApiContract.LEGACY))
