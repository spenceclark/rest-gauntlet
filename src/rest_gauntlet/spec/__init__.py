"""The reduced InvenTree specification. See docs/reduced-spec.md."""

from .load import load_reduced_spec
from .reduce import reduce_document

__all__ = ["load_reduced_spec", "reduce_document"]
