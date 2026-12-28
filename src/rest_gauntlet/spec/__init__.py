"""The reduced InvenTree specification. See docs/reduced-spec.md."""

from .load import load_reduced_spec
from .reduce import PATH_PREFIXES, reduce_document

__all__ = ["PATH_PREFIXES", "load_reduced_spec", "reduce_document"]
