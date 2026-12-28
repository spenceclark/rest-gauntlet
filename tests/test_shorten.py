import json
from typing import Any

import pytest

from rest_gauntlet.gateway import NOTICE, shorten

CAP = 2000


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


ROWS = [{"pk": pk, "price": 1.10, "name": 'é"\\' * (pk % 7), "tags": [1, 2]} for pk in range(300)]


def test_a_response_that_fits_is_untouched() -> None:
    text = ' {"results": [1.10, 2e3]} '
    assert shorten(text, len(text)) == text
    assert shorten("not json", CAP) == "not json"


@pytest.mark.parametrize("cap", range(600, 3000, 37))
def test_a_page_keeps_whole_items_and_every_other_field(cap: int) -> None:
    page = {"count": 4000, "next": "http://x/?offset=300", "previous": None, "results": ROWS}
    text = shorten(dump(page), cap)
    assert len(text) <= cap
    body = json.loads(text)
    assert next(iter(body)) == NOTICE  # Read before the data, not after it.
    kept = body["results"]
    assert kept == ROWS[: len(kept)]
    assert f"`results` has only the first {len(kept)} of the 300 items" in body.pop(NOTICE)
    assert body == {**page, "results": kept}
    assert "link" not in text.partition('"count"')[0]
    # As many as fit, allowing for the comma and the digits in the notice.
    assert len(text) + len(dump(ROWS[len(kept)])) + 5 > cap


def test_a_bare_list_goes_under_a_key() -> None:
    body = json.loads(shorten(dump(ROWS), CAP))
    assert list(body) == [NOTICE, "items"]
    assert body["items"] == ROWS[: len(body["items"])]
    assert "`items` has only the first" in body[NOTICE]
    assert "Other fields" not in body[NOTICE]


def test_the_longest_list_is_the_one_shortened() -> None:
    body = json.loads(shorten(dump({"pk": 1, "tags": [1, 2], "lines": ROWS}), CAP))
    assert (body["pk"], body["tags"]) == (1, [1, 2])
    assert 0 < len(body["lines"]) < 300


@pytest.mark.parametrize(
    "value",
    [
        {"notes": "x" * 5000},
        ["x" * 5000],
        {"results": [{"notes": "x" * 5000}]},
        "x" * 5000,
        {"notes": "x" * 5000, "results": [1, 2]},
    ],
)
def test_what_cannot_be_shortened_is_left_out_and_said_so(value: Any) -> None:
    body = json.loads(shorten(dump(value), CAP))
    assert list(body) == [NOTICE]
    assert "none of it is shown" in body[NOTICE]


@pytest.mark.parametrize("text", ["<html>" + 'é"\n\x00' * 5000, "[" * 200_000, dump(ROWS)[:-1]])
def test_a_body_that_is_not_json_keeps_its_start(text: str) -> None:
    short = shorten(text, CAP)
    assert CAP * 0.8 < len(short) <= CAP
    body = json.loads(short)
    assert list(body) == [NOTICE, "text"]
    assert text.startswith(body["text"])


@pytest.mark.parametrize("text", [dump(ROWS), "x" * 5000])
def test_a_tiny_cap_still_gives_valid_json(text: str) -> None:
    assert NOTICE in json.loads(shorten(text, 20))
