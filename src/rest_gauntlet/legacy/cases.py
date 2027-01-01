"""Part 2's questions come in pairs, and each has one answer key for every profile.

The public file holds `PairedCase` and the private one `ProfileKeys`. Neither is in this repository
until the runs are finished. Never load a key in a process that serves an agent.
"""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import Field, model_validator

from rest_gauntlet.contracts import Answered, Case, CaseKey, Category
from rest_gauntlet.contracts._base import Contract

from .profiles import Profile


class Stratum(StrEnum):
    ROUTINE = "routine"
    INTERFACE = "interface"
    RECORDS = "records"
    BOTH = "both"
    INTERPRETATION = "interpretation"


class Role(StrEnum):
    FOCAL = "focal"
    CONTROL = "control"
    """Shares the scenario, and avoids its main trap."""


class Transition(StrEnum):
    """What happens to the right answer when the records change. Fixed before any model runs."""

    STABLE = "stable"
    VALUE = "value"
    STATUS = "status"


class PairedCase(Contract):
    """Only `case.prompt()` is ever shown to a model."""

    case: Case
    pair_id: str = Field(min_length=1)
    role: Role
    stratum: Stratum
    group_id: str = Field(min_length=1, description="Scenarios that are not independent share one")
    exposures: tuple[str, ...] = Field(
        default=(), description="Interface mappings and record changes that it should meet"
    )

    @model_validator(mode="after")
    def _category(self) -> PairedCase:
        # Whether it can be answered depends on the profile, so only `grader_case` says so.
        if self.case.category is Category.UNANSWERABLE:
            raise ValueError("use the category that the question has when it can be answered")
        return self


class ProfileKeys(Contract):
    """Private ground truth for one question."""

    case_id: str
    transition: Transition
    keys: Mapping[Profile, CaseKey]
    evidence: str = Field(
        min_length=1,
        description="Why each answer is right. For an abstention: the readings, or what is missing",
    )

    @model_validator(mode="after")
    def _consistent(self) -> ProfileKeys:
        if set(self.keys) != set(Profile):
            raise ValueError("give a key for each of the four profiles")
        if any(key.case_id != self.case_id for key in self.keys.values()):
            raise ValueError("a key belongs to another question")
        answers = {profile: key.expected for profile, key in self.keys.items()}
        # A new interface must never change what is true.
        for original, legacy in (
            (Profile.CLEAN, Profile.LEGACY),
            (Profile.DIRTY, Profile.ENTERPRISE),
        ):
            if answers[original] != answers[legacy]:
                raise ValueError(f"{original} and {legacy} have the same records but other answers")
        before, after = answers[Profile.CLEAN], answers[Profile.DIRTY]
        if before == after:
            found = Transition.STABLE
        elif isinstance(before, Answered) and isinstance(after, Answered):
            found = Transition.VALUE
        else:
            found = Transition.STATUS
        if found is not self.transition:
            raise ValueError(f"the keys show a transition of {found}, not {self.transition}")
        return self


def grader_case(paired: PairedCase, key: CaseKey) -> Case:
    """The case as Part 1's key checks need it, for grading only. Its prompt is the same."""
    if isinstance(key.expected, Answered):
        return paired.case
    return paired.case.model_copy(update={"category": Category.UNANSWERABLE})
