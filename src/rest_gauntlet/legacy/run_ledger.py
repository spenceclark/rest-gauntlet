"""One spend journal and one cap for every Part 2 study.

The journal is Part 1's, with `run` set to `<study>/<record_id>`. Its lock also keeps two studies
from running at once, because paid runs must have both fixture copies to themselves.
"""

import json
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

from rest_gauntlet.benchmark.setup import ROOT
from rest_gauntlet.runner import SpendLedger
from rest_gauntlet.runner.execute import _lock

from .fixture import HOME
from .study import StudyName

CAP_FILE = ROOT / "config/legacy.toml"


def load_cap(path: Path = CAP_FILE) -> Decimal:
    settings = tomllib.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    cap = Decimal(settings["cap_usd"])
    if not (cap.is_finite() and cap > 0):
        raise ValueError(f"{path}: cap_usd must be above zero")
    return cap


def journal_path(home: Path = HOME) -> Path:
    return home / "spend.jsonl"


class StudyLedger(SpendLedger):
    """Counts what every study ever spent against `cap`, and this study's part against `ceiling`."""

    def __init__(
        self, study: StudyName, cap: Decimal, home: Path, ceiling: Decimal | None = None
    ) -> None:
        super().__init__(cap, journal_path(home))
        self._study = study
        if ceiling is not None:
            elsewhere = self.total - sum(spend_by_record(study, home).values(), Decimal(0))
            self.ceiling = min(cap, elsewhere + ceiling)

    def reserve(self, run: str, amount: Decimal) -> str:
        return super().reserve(f"{self._study}/{run}", amount)


@contextmanager
def open_ledger(
    study: StudyName, cap: Decimal, home: Path = HOME, ceiling: Decimal | None = None
) -> Iterator[StudyLedger]:
    """Raises RuntimeError while another study is running."""
    home.mkdir(parents=True, exist_ok=True)
    with (home / "spend.lock").open("a+b") as lock:
        _lock(lock, journal_path(home))
        yield StudyLedger(study, cap, home, ceiling)


def whole_lines(path: Path) -> list[dict[str, Any]]:
    """For reading a file that a running study may be writing. Changes nothing."""
    if not path.exists():
        return []
    data = path.read_bytes()
    return [json.loads(line) for line in data[: data.rfind(b"\n") + 1].splitlines()]


def _spend(home: Path) -> dict[str, Decimal]:
    """USD by `<study>/<record_id>`. Requests that never settled stand at their worst case."""
    runs: dict[str, str] = {}
    amounts: dict[str, Decimal] = {}
    for entry in whole_lines(journal_path(home)):
        request = entry["request"]
        runs.setdefault(request, entry.get("run", ""))
        amounts[request] = Decimal(entry["usd"])
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    for request, amount in amounts.items():
        totals[runs[request]] += amount
    return dict(totals)


def spend_by_record(study: StudyName, home: Path = HOME) -> dict[str, Decimal]:
    """USD by record ID. Runs that were interrupted are here too, although they have no record."""
    return {
        run.removeprefix(f"{study}/"): amount
        for run, amount in _spend(home).items()
        if run.startswith(f"{study}/")
    }


def spend_by_study(home: Path = HOME) -> dict[str, Decimal]:
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    for run, amount in _spend(home).items():
        totals[run.partition("/")[0]] += amount
    return dict(totals)
