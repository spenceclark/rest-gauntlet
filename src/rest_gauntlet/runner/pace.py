"""Spaces out model requests, so that a provider's token limit does not decide how fast runs are."""

import asyncio
from collections.abc import Callable

# Providers count tokens a little differently, so aim below the limit.
_SHARE = 0.95


class TokenPacer:
    """One for all runs of a schedule. The allowance refills steadily, and starts full."""

    def __init__(self, tokens_a_minute: int, now: Callable[[], float] | None = None) -> None:
        if tokens_a_minute <= 0:
            raise ValueError("tokens_a_minute must be positive")
        self._most = _SHARE * tokens_a_minute
        self._now = now or (lambda: asyncio.get_running_loop().time())
        self._left = self._most
        self._at: float | None = None

    def take(self, tokens: int) -> float:
        """Books the tokens of one request, and returns how many seconds it must wait first."""
        now = self._now()
        if self._at is not None:
            self._left = min(self._most, self._left + (now - self._at) * self._most / 60)
        self._at = now
        # A request above the whole limit can only be tried with a full allowance.
        self._left -= min(tokens, self._most)
        return max(0.0, -self._left * 60 / self._most)
