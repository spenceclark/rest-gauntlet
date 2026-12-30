import hashlib
import json
from pathlib import Path

import yaml

from rest_gauntlet.contracts import Operation, ReducedSpec

from .reduce import to_compact_json

DATA = Path(__file__).parent / "data"
OPENAPI_PATH = DATA / "openapi.json"
MANIFEST_PATH = DATA / "operations.json"
SOURCE_PATH = Path(__file__).parents[3] / "third_party/inventree-schema/api-608.yaml"


def load_reduced_spec() -> ReducedSpec:
    """Read the committed files. Fails if the document does not match the manifest."""
    raw = OPENAPI_PATH.read_bytes()
    manifest = json.loads(MANIFEST_PATH.read_bytes())
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest["sha256"]:
        raise ValueError(f"{OPENAPI_PATH.name} does not match {MANIFEST_PATH.name}: {digest}")
    compact = raw.decode()
    return ReducedSpec(
        document=json.loads(compact),
        compact_json=compact,
        operations=tuple(Operation.model_validate(op) for op in manifest["operations"]),
        sha256=digest,
    )


def load_whole_spec() -> ReducedSpec:
    """The published schema with nothing removed, only rewritten from YAML as compact JSON.

    `operations` has every method, although the gateway allows only the usual 150 reads.
    """
    source = SOURCE_PATH.read_bytes()
    expected = json.loads(MANIFEST_PATH.read_bytes())["source"]["sha256"]
    if (digest := hashlib.sha256(source).hexdigest()) != expected:
        raise ValueError(f"{SOURCE_PATH.name} has SHA-256 {digest}, expected {expected}")
    document = yaml.load(source, Loader=yaml.CSafeLoader)
    compact = to_compact_json(document)
    return ReducedSpec(
        document=document,
        compact_json=compact,
        operations=tuple(
            Operation(operation_id=item["operationId"], path=path, tag=item.get("tags", [""])[0])
            for path, methods in document["paths"].items()
            for item in methods.values()
        ),
        sha256=hashlib.sha256(compact.encode()).hexdigest(),
    )
