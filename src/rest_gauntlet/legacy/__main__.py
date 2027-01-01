"""`uv run python -m rest_gauntlet.legacy <command>`. Each command belongs to one module."""

import sys
from importlib import import_module

# `module:function`, called with the remaining arguments. Imported only when used, so each piece of
# the plan can add its own module without editing this file.
COMMANDS = {
    "build": "fixture_cli:build",
    "verify": "fixture_cli:verify",
    "stop": "fixture_cli:stop",
    "demo": "demo:main",
    "check-cases": "case_checks:main",
    "pilot": "runs:pilot",
    "freeze": "runs:freeze",
    "run": "runs:run",
    "grade": "grading:main",
    "report": "report:main",
}


def main(arguments: list[str]) -> int:
    if not arguments or arguments[0] not in COMMANDS:
        print(f"usage: python -m rest_gauntlet.legacy {{{','.join(COMMANDS)}}} ...")
        return 2
    module, name = COMMANDS[arguments[0]].split(":")
    try:
        loaded = import_module(f"rest_gauntlet.legacy.{module}")
    except ModuleNotFoundError as error:
        if error.name != f"rest_gauntlet.legacy.{module}":
            raise
        print(f"{arguments[0]} is not built yet. See docs/legacy-plan.md")
        return 2
    status: int = getattr(loaded, name)(arguments[1:])
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
