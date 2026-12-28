"""Shortens a long response to the shared cap, as valid JSON that says it is incomplete.

Whole items are dropped from the end of the longest list, and one key is added at the front. All
other fields stay as the API sent them. The message is the same for every endpoint and strategy,
and names no parameters, so it teaches nothing about the API.
"""

import json
from typing import Any

NOTICE = "response_incomplete"

_ADVICE = "To get the rest, make smaller requests: fewer items at a time, or a narrower selection."


def shorten(text: str, cap: int) -> str:
    """`text` if it fits, or a JSON object of at most `cap` characters with a NOTICE key.

    A cap below about 400 characters may be exceeded by the notice itself.
    """
    if len(text) <= cap:
        return text
    try:
        body = json.loads(text)
    except ValueError, RecursionError:
        return _shorten_text(text, cap)
    # A bare list has no room for a notice, so it goes under a key.
    whole: dict[str, Any] = {"items": body} if isinstance(body, list) else body
    if isinstance(whole, dict):
        lists = {name: len(_dump(v)) for name, v in whole.items() if isinstance(v, list) and v}
        if lists:
            name = max(lists, key=lambda key: lists[key])
            if shortened := _shorten_list(whole, name, cap):
                return shortened
    return _dump({NOTICE: f"This response was too long, so none of it is shown. {_ADVICE}"})


def _shorten_list(whole: dict[str, Any], name: str, cap: int) -> str | None:
    items = whole[name]

    def build(kept: int) -> str:
        notice = (
            f"This response was too long, so it is incomplete: `{name}` has only the first {kept}"
            f" of the {len(items)} items the API sent. {_ADVICE}"
        )
        if len(whole) > 1:
            notice += " Other fields are as the API sent them and ignore the missing items."
        return _dump({NOTICE: notice, **whole, name: items[:kept]})

    # Allows for the longest notice, so the result fits whatever number is kept.
    room = cap - len(build(0)) - len(str(len(items)))
    kept = 0
    for item in items:
        room -= len(_dump(item)) + 1
        if room < 0:
            break
        kept += 1
    return build(kept) if kept else None


def _shorten_text(text: str, cap: int) -> str:
    notice = f"This response was too long, so it is incomplete: only its start is shown. {_ADVICE}"
    room = max(0, cap - len(_dump({NOTICE: notice, "text": ""})))
    kept = text[:room]
    # Escaping can make the text longer.
    while kept and (over := len(_dump(kept)) - 2 - room) > 0:
        kept = kept[: -max(1, over // 6)]
    return _dump({NOTICE: notice, "text": kept})


def _dump(value: Any) -> str:
    """Writes JSON the way InvenTree does, so items keep their original spelling."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
