"""The small part of the OpenAPI Overlay format that strategy D needs.

Files are written to Overlay 1.0.0, but have not been tried with another tool. This module
applies only updates to one named parameter or schema property. It refuses anything else,
including a target that matches nothing, which the standard would ignore.
"""

import copy
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import yaml

_PARAMETER = re.compile(r"\$\.paths\['([^']+)'\]\.get\.parameters\[\?@\.name=='([^']+)'\]")
_PROPERTY = re.compile(r"\$\.components\.schemas\['([^']+)'\]\.properties\['([^']+)'\]")


def parameter_target(path: str, name: str) -> str:
    return f"$.paths['{path}'].get.parameters[?@.name=='{name}']"


def property_target(schema: str, name: str) -> str:
    return f"$.components.schemas['{schema}'].properties['{name}']"


@dataclass(frozen=True)
class Action:
    target: str
    update: dict[str, str]


@dataclass(frozen=True)
class Overlay:
    actions: tuple[Action, ...]

    def to_yaml(self) -> str:
        document = {
            "overlay": "1.0.0",
            "info": {"title": "InvenTree API annotations", "version": "1"},
            "actions": [{"target": a.target, "update": a.update} for a in self.actions],
        }
        return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=100)

    @classmethod
    def from_yaml(cls, text: str) -> Overlay:
        document = yaml.safe_load(text)
        if document["overlay"] != "1.0.0":
            raise ValueError(f"unsupported overlay version {document['overlay']}")
        actions = []
        for action in document["actions"]:
            if set(action) != {"target", "update"}:
                raise ValueError(f"unsupported overlay action: {sorted(action)}")
            actions.append(Action(action["target"], action["update"]))
        return cls(tuple(actions))

    def apply(self, document: Mapping[str, Any]) -> dict[str, Any]:
        """Returns a changed copy. Only adds `x-` keys, so the original text always survives."""
        result = copy.deepcopy(dict(document))
        for action in self.actions:
            node = _find(result, action.target)
            if bad := [key for key in action.update if not key.startswith("x-") or key in node]:
                raise ValueError(f"{action.target}: cannot set {', '.join(bad)}")
            node.update(action.update)
        return result


def _find(document: dict[str, Any], target: str) -> dict[str, Any]:
    found: list[dict[str, Any]] = []
    if match := _PARAMETER.fullmatch(target):
        operation = document["paths"].get(match[1], {}).get("get", {})
        found = [p for p in operation.get("parameters", []) if p["name"] == match[2]]
    elif match := _PROPERTY.fullmatch(target):
        schema = document["components"]["schemas"].get(match[1], {})
        found = [value for key, value in schema.get("properties", {}).items() if key == match[2]]
    if len(found) != 1:
        raise ValueError(f"{target} must match one parameter or property, found {len(found)}")
    return found[0]
