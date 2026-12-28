"""Maps each provider's own usage fields to the shared, non-overlapping token counts.

Anthropic reports uncached input on its own. OpenAI and OpenRouter report one input total that
already contains cache reads and writes, so both are subtracted here.
"""

from collections.abc import Mapping
from typing import Any

from rest_gauntlet.contracts import Family, Route

type Counts = dict[str, int | None]


def _count(source: Any, *path: str) -> int | None:
    for name in path:
        if not isinstance(source, Mapping):
            return None
        source = source.get(name)
    is_count = isinstance(source, int) and not isinstance(source, bool) and source >= 0
    return source if is_count else None


def _uncached(total: int | None, read: int | None, write: int | None) -> int | None:
    """Unknown reads leave the split unknown. A provider that omits writes counts them here."""
    if total is None or read is None:
        return None
    rest = total - read - (write or 0)
    return rest if rest >= 0 else None


def _anthropic(usage: Mapping[str, Any]) -> Counts:
    write_5m = _count(usage, "cache_creation", "ephemeral_5m_input_tokens")
    write_1h = _count(usage, "cache_creation", "ephemeral_1h_input_tokens")
    if write_5m is None and write_1h is None and _count(usage, "cache_creation_input_tokens") == 0:
        write_5m = write_1h = 0
    return {
        "uncached_input_tokens": _count(usage, "input_tokens"),
        "cache_read_tokens": _count(usage, "cache_read_input_tokens"),
        "cache_write_5m_tokens": write_5m,
        "cache_write_1h_tokens": write_1h,
        "output_tokens": _count(usage, "output_tokens"),
        "reasoning_tokens": _count(usage, "output_tokens_details", "thinking_tokens"),
    }


def _openai(usage: Mapping[str, Any]) -> Counts:
    read = _count(usage, "input_tokens_details", "cached_tokens")
    write = _count(usage, "input_tokens_details", "cache_write_tokens")
    # The contract has no 12-hour field and providers.py never asks for one. If one appears,
    # leave the split unknown rather than price it at the 30-minute rate.
    twelve_hour = _count(
        usage, "input_tokens_details", "cache_write_tokens_details", "ttl_12h_tokens"
    )
    if twelve_hour:
        write = None
    total = None if twelve_hour else _count(usage, "input_tokens")
    return {
        "uncached_input_tokens": _uncached(total, read, write),
        "cache_read_tokens": read,
        "cache_write_30m_tokens": write,
        "output_tokens": _count(usage, "output_tokens"),
        "reasoning_tokens": _count(usage, "output_tokens_details", "reasoning_tokens"),
    }


def _openrouter(usage: Mapping[str, Any], family: Family) -> Counts:
    read = _count(usage, "prompt_tokens_details", "cached_tokens")
    write = _count(usage, "prompt_tokens_details", "cache_write_tokens")
    # OpenRouter does not report a write's lifetime. It documents 5 minutes for Alibaba Qwen.
    # A write with no known lifetime has no field, so leave the whole split unknown.
    unplaced = bool(write) and family is not Family.QWEN
    total = None if unplaced else _count(usage, "prompt_tokens")
    return {
        "uncached_input_tokens": _uncached(total, read, write),
        "cache_read_tokens": read,
        "cache_write_5m_tokens": None if unplaced else write,
        "output_tokens": _count(usage, "completion_tokens"),
        "reasoning_tokens": _count(usage, "completion_tokens_details", "reasoning_tokens"),
    }


def map_usage(route: Route, family: Family, usage: Mapping[str, Any]) -> Counts:
    """Token fields for a UsageRecord. Anything missing or inconsistent is None."""
    match route:
        case Route.ANTHROPIC:
            counts = _anthropic(usage)
        case Route.OPENAI:
            counts = _openai(usage)
        case Route.OPENROUTER:
            counts = _openrouter(usage, family)
    output, reasoning = counts["output_tokens"], counts["reasoning_tokens"]
    if output is not None and reasoning is not None and reasoning > output:
        counts["reasoning_tokens"] = None
    return counts
