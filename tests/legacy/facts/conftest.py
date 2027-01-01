from collections.abc import Iterator

import pytest

from .survey import Api, open_api


@pytest.fixture(scope="session")
def api() -> Iterator[Api]:
    """One for all files, because it keeps the whole lists that it has read."""
    with open_api() as opened:
        yield opened
