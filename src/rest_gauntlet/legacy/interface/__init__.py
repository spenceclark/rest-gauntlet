"""The legacy API contract. See docs/legacy-interface.md."""

from .document import load_legacy_spec, operation_ids
from .translate import LegacyTranslator

__all__ = ["LegacyTranslator", "load_legacy_spec", "operation_ids"]
