import argparse
from pathlib import Path

from .build import SOURCE_PATH, build
from .load import MANIFEST_PATH, OPENAPI_PATH


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rest_gauntlet.spec", description="Rebuild the reduced specification"
    )
    parser.add_argument("--source", type=Path, default=SOURCE_PATH)
    parser.add_argument("--check", action="store_true", help="compare only, and write nothing")
    args = parser.parse_args()
    built = build(args.source.read_bytes())
    outputs = {OPENAPI_PATH: built.openapi, MANIFEST_PATH: built.manifest}
    if args.check:
        stale = [p.name for p, data in outputs.items() if not p.exists() or p.read_bytes() != data]
        print(f"out of date: {', '.join(stale)}" if stale else "up to date")
        return 1 if stale else 0
    for path, data in outputs.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        print(f"{path.name}: {len(data):,} bytes")
    return 0


raise SystemExit(main())
