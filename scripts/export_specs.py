"""Write the reduced spec, and strategy D's enriched version of it, for other tools to read.

uv run python scripts/export_specs.py runs/specs
"""

import argparse
import hashlib
import json
from pathlib import Path

from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.domain import OVERLAY_PATH
from rest_gauntlet.strategies.overlay import Overlay


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    directory: Path = parser.parse_args().directory
    directory.mkdir(parents=True, exist_ok=True)
    spec = load_reduced_spec()
    enriched = Overlay.from_yaml(OVERLAY_PATH.read_text(encoding="utf-8")).apply(spec.document)
    text = json.dumps(enriched, separators=(",", ":"), ensure_ascii=False)
    for name, content in (("original", spec.compact_json), ("enriched", text)):
        raw = content.encode()
        (directory / f"{name}.json").write_bytes(raw)
        print(f"{name}.json: {len(raw):,} bytes, SHA-256 {hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    main()
