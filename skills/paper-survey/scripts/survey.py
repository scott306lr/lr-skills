#!/usr/bin/env python3
"""The one program of the skill: `survey.py COMMAND DIR ...`. See
paper_survey/cli.py for its commands.

This file runs on a Python as old as 3.6, so that one that is too old says so instead
of stumbling over the syntax of the modules. It takes them up only after the check, and
by runpy: an import has its place at the top of a file, which is before the check.
"""

import runpy
import sys

NEEDED = (3, 10)


def main() -> None:
    has = tuple(sys.version_info)[:2]
    if has < NEEDED:
        needed, old = (".".join(map(str, version)) for version in (NEEDED, has))
        what = f"survey.py needs Python {needed} or newer, and this is {old}."
        sys.exit(f"{what} Install one, and use it in place of this {sys.executable}")
    _ = runpy.run_module("paper_survey.cli", run_name="__main__")


if __name__ == "__main__":
    main()
