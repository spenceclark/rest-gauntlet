"""The reduced OpenAPI document, produced in Phase 2 and read by the strategies."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ._base import Contract


class Operation(Contract):
    operation_id: str
    path: str
    tag: str


@dataclass(frozen=True)
class ReducedSpec:
    document: Mapping[str, Any]
    compact_json: str
    operations: tuple[Operation, ...]
    sha256: str
