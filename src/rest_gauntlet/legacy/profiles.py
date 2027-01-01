"""The four environments. Each pairs one API contract with one version of the records."""

from enum import StrEnum
from typing import NamedTuple


class ApiContract(StrEnum):
    ORIGINAL = "original"
    LEGACY = "legacy"


class Records(StrEnum):
    ORIGINAL = "original"
    MODIFIED = "modified"


class Profile(StrEnum):
    """Never shown to a model, and never part of a question, tool name or API payload."""

    CLEAN = "clean"
    LEGACY = "legacy"
    DIRTY = "dirty"
    ENTERPRISE = "enterprise"

    @property
    def contract(self) -> ApiContract:
        return _PAIRS[self].contract

    @property
    def records(self) -> Records:
        return _PAIRS[self].records


class _Pair(NamedTuple):
    contract: ApiContract
    records: Records


_PAIRS = {
    Profile.CLEAN: _Pair(ApiContract.ORIGINAL, Records.ORIGINAL),
    Profile.LEGACY: _Pair(ApiContract.LEGACY, Records.ORIGINAL),
    Profile.DIRTY: _Pair(ApiContract.ORIGINAL, Records.MODIFIED),
    Profile.ENTERPRISE: _Pair(ApiContract.LEGACY, Records.MODIFIED),
}
