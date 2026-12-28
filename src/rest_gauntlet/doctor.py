"""Checks this computer has what the benchmark needs. Never prints a key."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

from rest_gauntlet.contracts import Route


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def _run(*command: str) -> tuple[bool, str]:
    # shutil.which finds .cmd and .exe wrappers on Windows.
    program = shutil.which(command[0])
    if program is None:
        return False, "not found on PATH"
    try:
        done = subprocess.run(
            [program, *command[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, type(error).__name__
    output = (done.stdout.strip() or done.stderr.strip()).splitlines()
    return done.returncode == 0, output[0] if output else f"exit code {done.returncode}"


def _command(name: str, *command: str) -> Check:
    return Check(name, *_run(*command))


def _node() -> Check:
    ok, detail = _run("node", "--version")
    if ok:
        major = detail.removeprefix("v").split(".")[0]
        ok = major.isdigit() and int(major) >= 22
        detail += "" if ok else " (need 22 or later)"
    return Check("node", ok, detail)


def _key(route: Route) -> Check:
    name = route.api_key_env
    present = bool(os.environ.get(name, "").strip())
    return Check(name, present, "set" if present else "not set in this environment")


def run_checks() -> list[Check]:
    version = sys.version_info
    return [
        Check("python", version[:2] == (3, 14), ".".join(map(str, version[:3]))),
        _command("uv", "uv", "--version"),
        _command("git", "git", "--version"),
        _node(),
        _command("npm", "npm", "--version"),
        _command("docker engine", "docker", "info", "--format", "{{.ServerVersion}} {{.OSType}}"),
        _command("docker compose", "docker", "compose", "version"),
        *(_key(route) for route in Route),
    ]
