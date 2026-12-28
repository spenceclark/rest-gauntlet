"""The hard spend ceiling.

Each request reserves its worst case in a journal before it is sent, and settles afterwards.
Requests that never settled, because the process died or the cost is unknown, keep counting at
their worst case. The total can therefore be too high but not too low.
"""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4


class SpendCeilingReached(Exception):
    """The next request could pass the ceiling, so it was not sent."""


class SpendLedger:
    def __init__(self, ceiling: Decimal, journal: Path | None = None) -> None:
        self.ceiling = ceiling
        self.reached = False
        self._journal = journal
        self._amounts: dict[str, Decimal] = {}
        if journal and journal.exists():
            for entry in read_jsonl(journal):
                self._amounts[entry["request"]] = Decimal(entry["usd"])

    @property
    def total(self) -> Decimal:
        """Settled cost plus outstanding reservations."""
        return sum(self._amounts.values(), Decimal(0))

    def reserve(self, run: str, amount: Decimal) -> str:
        if self.total + amount > self.ceiling:
            self.reached = True
            raise SpendCeilingReached(
                f"spend ceiling: {self.total} USD committed, next request could cost {amount}, "
                f"ceiling is {self.ceiling}"
            )
        request = uuid4().hex
        self._write(request, amount, {"event": "reserved", "run": run})
        return request

    def settle(self, request: str, amount: Decimal | None, basis: str) -> None:
        """`amount` of None means the cost is unknown, and the reservation stands."""
        if amount is None:
            amount, basis = self._amounts[request], "worst_case"
        self._write(request, amount, {"event": "settled", "basis": basis})

    def _write(self, request: str, amount: Decimal, extra: dict[str, str]) -> None:
        self._amounts[request] = amount
        if self._journal:
            append_jsonl(self._journal, {"request": request, "usd": str(amount), **extra})


def append_jsonl(path: Path, value: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(value, separators=(",", ":")) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Reads whole lines, and removes a last line cut short by a crash."""
    data = path.read_bytes()
    whole = data[: data.rfind(b"\n") + 1]
    if len(whole) < len(data):
        with path.open("r+b") as file:
            file.truncate(len(whole))
    return [json.loads(line) for line in whole.decode("utf-8").splitlines()]
