"""The seam between the facade and an API contract.

A translator turns one public request into one upstream request, and the whole upstream body into
the public one. It has no I/O and cannot ask for a second request. The original contract passes
everything through. The legacy one is a piece of its own: see docs/legacy-plan.md.
"""

from dataclasses import dataclass
from importlib import import_module
from typing import Protocol

import httpx2

from rest_gauntlet.contracts import ReducedSpec
from rest_gauntlet.spec import load_reduced_spec

from .profiles import ApiContract


@dataclass(frozen=True)
class UpstreamRequest:
    path: str
    params: httpx2.QueryParams
    applied: tuple[str, ...] = ()
    """IDs of the mappings used, for the private trace."""


@dataclass(frozen=True)
class PublicBody:
    text: str
    applied: tuple[str, ...] = ()


class InvalidRequest(Exception):
    """The public contract refuses this request. The facade answers with this 4xx itself."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(body)
        self.status_code = status_code
        self.body = body


class Translator(Protocol):
    def request(self, path: str, params: httpx2.QueryParams) -> UpstreamRequest:
        """Raises InvalidRequest for anything the public contract does not accept."""
        ...

    def body(
        self, path: str, params: httpx2.QueryParams, status_code: int, text: str
    ) -> PublicBody:
        """`path` and `params` are the public request's. `text` already has the public origin."""
        ...


class PassThrough:
    def request(self, path: str, params: httpx2.QueryParams) -> UpstreamRequest:
        return UpstreamRequest(path, params)

    def body(
        self, path: str, params: httpx2.QueryParams, status_code: int, text: str
    ) -> PublicBody:
        return PublicBody(text)


# Each is `module:name`, called with no arguments. Imported only when used.
_LEGACY_TRANSLATOR = "rest_gauntlet.legacy.interface:LegacyTranslator"
_LEGACY_SPEC = "rest_gauntlet.legacy.interface:load_legacy_spec"


def load_translator(contract: ApiContract) -> Translator:
    if contract is ApiContract.ORIGINAL:
        return PassThrough()
    translator: Translator = _load(_LEGACY_TRANSLATOR)
    return translator


def load_contract_spec(contract: ApiContract) -> ReducedSpec:
    """The one document that every profile with this contract gives its strategies."""
    if contract is ApiContract.ORIGINAL:
        return load_reduced_spec()
    spec: ReducedSpec = _load(_LEGACY_SPEC)
    return spec


def _load(target: str):  # type: ignore[no-untyped-def]
    module, name = target.split(":")
    return getattr(import_module(module), name)()
