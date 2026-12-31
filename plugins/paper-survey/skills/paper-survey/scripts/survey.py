#!/usr/bin/env python3
"""`survey.py COMMAND DIR ...`: the commands are in paper_survey/cli.py.

This file parses on Python 3.6, so that an old one says what it needs and does not
stumble over the syntax of the modules. They load only after the check."""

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
