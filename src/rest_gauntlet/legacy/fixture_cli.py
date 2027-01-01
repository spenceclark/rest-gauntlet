"""Builds, checks and stops the two fixture copies."""

import argparse

from .fixture import COPIES, Copy, differences, start
from .fixture import build as build_copy
from .fixture import stop as stop_copy
from .profiles import Records


def _copies(command: str, arguments: list[str], *, named: bool = False) -> list[Copy]:
    parser = argparse.ArgumentParser(prog=f"rest_gauntlet.legacy {command}")
    parser.add_argument("records", nargs="+" if named else "*", type=Records, metavar="COPY")
    chosen: list[Records] = parser.parse_args(arguments).records or list(Records)
    return [COPIES[records] for records in chosen]


def _report(copy: Copy) -> bool:
    changed = differences(copy)
    print(
        f"{copy.records} at {copy.origin}: " + (f"differs in {changed}" if changed else "matches")
    )
    return not changed


def build(arguments: list[str]) -> int:
    """Replaces the data in each copy, so it must be named. Nothing may be using it.

    The copies are shared by every worktree, but the recipe is this worktree's own.
    """
    good = True
    for copy in _copies("build", arguments, named=True):
        build_copy(copy)
        good &= _report(copy)
    return 0 if good else 1


def verify(arguments: list[str]) -> int:
    """Starts each copy if it is stopped, and compares its data with what was recorded."""
    good = True
    for copy in _copies("verify", arguments):
        start(copy)
        good &= _report(copy)
    return 0 if good else 1


def stop(arguments: list[str]) -> int:
    for copy in _copies("stop", arguments):
        stop_copy(copy)
    return 0
