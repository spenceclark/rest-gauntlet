"""What identifies a Part 2 run, and where a study keeps its files.

Part 1's `RunKey` and `RunRecord` are unchanged and do not know about profiles. A study keeps the
runs of each profile in a directory of their own, so the directory says which profile they used.
"""

from pathlib import Path
from typing import Annotated

from pydantic import Field

from rest_gauntlet.contracts import RunKey
from rest_gauntlet.contracts._base import Contract

from .fixture import HOME
from .profiles import Profile

type StudyName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]


class StudyKey(Contract):
    """One scheduled attempt in one profile."""

    study: StudyName
    profile: Profile
    run: RunKey

    def __str__(self) -> str:
        return f"{self.study}/{self.profile}/{self.run}"


def study_directory(study: StudyName, home: Path = HOME) -> Path:
    """Holds the study's manifest and a directory for each profile.

    The spend ledger is not here. One in `home` covers every study, as the spending cap does.
    """
    return home / "studies" / study


def cell_directory(study: StudyName, profile: Profile, home: Path = HOME) -> Path:
    return study_directory(study, home) / profile
