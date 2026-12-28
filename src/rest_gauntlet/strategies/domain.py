"""Strategies C and D: strategy B plus the locked fact register, as a skill or as annotations.

The files in `data/` are generated. Rebuild them after the register changes:

    uv run python -m rest_gauntlet.strategies.domain           # write
    uv run python -m rest_gauntlet.strategies.domain --check   # compare only
"""

import json
import sys
from pathlib import Path

from rest_gauntlet.contracts import StrategyId
from rest_gauntlet.facts import Fact, load_facts
from rest_gauntlet.spec import load_reduced_spec

from .discovery import DiscoveryStrategy
from .guidance import (
    Annotation,
    Generated,
    GuidanceFact,
    ParameterPlace,
    PropertyPlace,
    generate,
)
from .overlay import Overlay

DATA = Path(__file__).parent / "data"
SKILL_PATH = DATA / "SKILL.md"
OVERLAY_PATH = DATA / "overlay.yaml"
FACT_MAP_PATH = DATA / "fact-map.json"


def skill_strategy() -> DiscoveryStrategy:
    """Strategy C: the skill is always in the prompt."""
    return DiscoveryStrategy(StrategyId.C, guidance=SKILL_PATH.read_text(encoding="utf-8"))


def overlay_strategy() -> DiscoveryStrategy:
    """Strategy D: operation and schema lookups show the annotations."""
    overlay = Overlay.from_yaml(OVERLAY_PATH.read_text(encoding="utf-8"))
    enriched = overlay.apply(load_reduced_spec().document)
    return DiscoveryStrategy(StrategyId.D, lookup_document=enriched)


def build() -> Generated:
    return generate([_guidance(fact) for fact in load_facts().facts], load_reduced_spec())


def _guidance(fact: Fact) -> GuidanceFact:
    annotations = []
    for affected in fact.affects:
        for at in affected.locations():
            place: ParameterPlace | PropertyPlace
            if at.operation is not None and at.parameter is not None:
                place = ParameterPlace(at.operation, at.parameter)
            elif at.schema_name is not None and at.property is not None:
                place = PropertyPlace(at.schema_name, at.property)
            else:
                raise ValueError(f"{fact.id}: incomplete location {at}")
            annotations.append(Annotation(place, affected.note, affected.semantic_type))
    return GuidanceFact(fact.id, fact.statement, tuple(annotations))


def outputs(generated: Generated) -> dict[Path, bytes]:
    fact_map = {"skill": generated.skill_ids, "overlay": generated.overlay_ids}
    return {
        SKILL_PATH: generated.skill.encode(),
        OVERLAY_PATH: generated.overlay.to_yaml().encode(),
        FACT_MAP_PATH: (json.dumps(fact_map, indent=2) + "\n").encode(),
    }


def main(arguments: list[str]) -> int:
    if arguments not in ([], ["--check"]):
        print(__doc__)
        return 2
    files = outputs(build())
    if arguments:
        stale = [p.name for p, data in files.items() if not p.exists() or p.read_bytes() != data]
        print(f"out of date: {', '.join(stale)}" if stale else "up to date")
        return 1 if stale else 0
    DATA.mkdir(exist_ok=True)
    for path, data in files.items():
        path.write_bytes(data)
        print(f"{path.name}: {len(data):,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
