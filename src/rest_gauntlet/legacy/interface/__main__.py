"""Prints the legacy OpenAPI document: uv run python -m rest_gauntlet.legacy.interface

For anyone who has to know the contract without reading the registry that makes it.
"""

import json
import sys

from .document import load_legacy_spec

if __name__ == "__main__":
    text = json.dumps(load_legacy_spec().document, indent=1, ensure_ascii=False)
    sys.stdout.buffer.write(text.encode() + b"\n")
