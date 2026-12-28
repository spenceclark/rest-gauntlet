"""Builds the committed files in data/ from the vendored schema."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .reduce import list_operations, reduce_document, to_compact_json

SOURCE_PATH = Path("third_party/inventree-schema/api-608.yaml")
SOURCE = {
    "repository": "https://github.com/inventree/schema",
    "commit": "e82a8f95d1d382458c5e342ccd29609ae718521f",
    "path": "export/608/api.yaml",
    "sha256": "12f3c1bb1ca31d6c2a45dc44612626d1150a7273aaaf6360a18752ded666ccd4",
}


@dataclass(frozen=True)
class BuiltSpec:
    openapi: bytes
    manifest: bytes


def build(source: bytes) -> BuiltSpec:
    digest = hashlib.sha256(source).hexdigest()
    if digest != SOURCE["sha256"]:
        raise ValueError(f"the source schema has SHA-256 {digest}, expected {SOURCE['sha256']}")
    document = reduce_document(yaml.load(source, Loader=yaml.CSafeLoader))
    operations = list_operations(document)
    openapi = to_compact_json(document).encode()
    manifest = {
        "source": SOURCE,
        "api_version": document["info"]["version"],
        "sha256": hashlib.sha256(openapi).hexdigest(),
        "bytes": len(openapi),
        "operation_count": len(operations),
        "operations_by_tag": dict(sorted(Counter(op.tag for op in operations).items())),
        "component_counts": {name: len(items) for name, items in document["components"].items()},
        "operations": [op.model_dump() for op in operations],
    }
    return BuiltSpec(openapi, (json.dumps(manifest, indent=2) + "\n").encode())
