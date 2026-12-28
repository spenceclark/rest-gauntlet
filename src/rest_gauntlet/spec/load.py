import hashlib
import json
from pathlib import Path

from rest_gauntlet.contracts import Operation, ReducedSpec

DATA = Path(__file__).parent / "data"
OPENAPI_PATH = DATA / "openapi.json"
MANIFEST_PATH = DATA / "operations.json"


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
