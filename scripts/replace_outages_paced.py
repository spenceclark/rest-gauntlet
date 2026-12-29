"""Replaces a schedule's outages one at a time, slowly enough for a provider's token limit.

uv run python scripts/replace_outages_paced.py 1000000 run DIR --replace-outages ...

The first number is the provider's limit in tokens a minute. The rest is the usual command, with
the options of the first start. Only the gap between runs differs: nothing inside a run changes,
and the gap comes before the run's clock starts.
"""

import asyncio
import sys
from typing import Any

from rest_gauntlet.benchmark import __main__ as command
from rest_gauntlet.benchmark import run as schedule
from rest_gauntlet.contracts import RunRecord
from rest_gauntlet.runner import BenchmarkRunLoop

SPARE = 1.25
INPUT = ("uncached_input_tokens", "cache_read_tokens", "cache_write_30m_tokens")
tokens_a_minute = int(sys.argv[1])


class PacedRunLoop(BenchmarkRunLoop):
    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._turn = asyncio.Lock()
        self._free_at = 0.0

    async def run(self, **options: Any) -> RunRecord:
        async with self._turn:
            now = asyncio.get_running_loop().time
            await asyncio.sleep(max(0.0, self._free_at - now()))
            started = now()
            record = await super().run(**options)
            used = sum(getattr(usage, name) or 0 for usage in record.usage for name in INPUT)
            # An outage may mean that the limit is used up, so let a whole minute pass.
            wait = 60.0 if record.usage and record.usage[-1].error else 0.0
            self._free_at = max(started + SPARE * 60 * used / tokens_a_minute, now() + wait)
            return record


if __name__ == "__main__":
    if "--replace-outages" not in sys.argv:
        raise SystemExit("this is only for --replace-outages")
    schedule.BenchmarkRunLoop = PacedRunLoop  # type: ignore[misc]
    raise SystemExit(command.main(sys.argv[2:]))
