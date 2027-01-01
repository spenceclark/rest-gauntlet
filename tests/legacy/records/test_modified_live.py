"""The modified copy, which only the worktree with the current recipe can check."""

import pytest
from test_live import KEY, WIDE

from rest_gauntlet.legacy.facade import profile_gateways
from rest_gauntlet.legacy.fixture import COPIES, differences
from rest_gauntlet.legacy.profiles import Profile, Records

pytestmark = pytest.mark.live


def test_the_modified_copy_holds_what_was_recorded() -> None:
    assert differences(COPIES[Records.MODIFIED]) == []


async def test_both_copies_list_units_in_the_same_order() -> None:
    async with (
        profile_gateways(Profile.CLEAN, WIDE)(KEY) as clean,
        profile_gateways(Profile.DIRTY, WIDE)(KEY) as dirty,
    ):
        assert (await clean.get("/api/units/all/")).text == (
            await dirty.get("/api/units/all/")
        ).text
