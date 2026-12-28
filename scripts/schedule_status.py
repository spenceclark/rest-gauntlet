"""Shows how a schedule is going, without naming any question.

uv run python scripts/schedule_status.py ~/.rest-gauntlet/runs/scored

Safe to run while the schedule is running, because it only reads.
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any


def lines(path: Path) -> list[dict[str, Any]]:
    """Whole lines only, since the last may still be being written."""
    if not path.exists():
        return []
    text = path.read_bytes()
    return [json.loads(line) for line in text[: text.rfind(b"\n") + 1].splitlines()]


def status(directory: Path) -> str:
    scheduled = len(json.loads((directory / "manifest.json").read_bytes())["schedule"])
    latest: dict[str, dict[str, Any]] = {}
    replacements: Counter[str] = Counter()
    for record in lines(directory / "records.jsonl"):
        key = json.dumps(record["key"], sort_keys=True)
        latest[key] = record
        replacements[key] += record["replaces"] is not None
    # A request's last line is its settled cost, or its reservation until then.
    spend = {entry["request"]: Decimal(entry["usd"]) for entry in lines(directory / "spend.jsonl")}
    spent = sum(spend.values(), Decimal(0))
    out = [f"{len(latest)} of {scheduled} runs recorded, ${spent:.2f} spent"]
    if latest:
        out.append(f"at this rate the whole schedule costs ${spent / len(latest) * scheduled:.2f}")
    endings = Counter((r["key"]["model"], r["outcome"]) for r in latest.values())
    out += [f"  {model}: {outcome} {n}" for (model, outcome), n in sorted(endings.items())]
    outages = [key for key, r in latest.items() if r["outcome"] == "infrastructure_error"]
    out.append(f"{len(outages)} outages to replace")
    if outages:
        out.append(
            f"most replacements of one still failing: {max(replacements[k] for k in outages)}"
        )
    errors = Counter((latest[k]["key"]["model"], str(latest[k]["error"])[:160]) for k in outages)
    out += [f"  {n} x {model}: {error}" for (model, error), n in errors.most_common(8)]
    for event in lines(directory / "starts.jsonl")[-2:]:
        when = event.get("stopped_at") or event.get("started_at")
        out.append(f"{event['event']} {when} {event.get('reason') or event.get('commit')}")
    return "\n".join(out)


if __name__ == "__main__":
    print(status(Path(sys.argv[1]).expanduser()))
