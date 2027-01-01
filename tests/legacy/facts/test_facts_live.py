"""One behaviour test per fact, on the Enterprise profile: uv run pytest -m live tests/legacy/facts

Each probe compares responses with SQL or with other responses. None contains an expected value
from the dataset, and none names a record. Reads only.
"""

import pytest
from test_facts_live import CHECKOUT

from rest_gauntlet.facts import load_facts as part_1_facts
from rest_gauntlet.legacy.facts import load_facts

from . import probes_contract, probes_merger, probes_original  # noqa: F401 - they fill PROBES
from .survey import PROBES, Api

pytestmark = pytest.mark.live


@pytest.mark.parametrize("fact_id", load_facts().ids)
def test_the_server_behaves_as_the_fact_says(fact_id: str, api: Api) -> None:
    PROBES[fact_id](api)


def test_quotes_from_inventree_are_in_the_pinned_source() -> None:
    """tests/test_facts_live.py checks that the checkout is the pinned commit."""
    register = load_facts()
    assert register.inventree_commit == part_1_facts().inventree_commit
    theirs = [f for f in register.facts if not f.source.path.startswith("docs/legacy-")]
    assert theirs
    for fact in theirs:
        text = (CHECKOUT / fact.source.path).read_text(encoding="utf-8")
        assert fact.source.quote in text, fact.id
