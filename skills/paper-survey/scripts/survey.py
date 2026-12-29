#!/usr/bin/env python3
"""The one program of the skill: `survey.py COMMAND DIR ...`. See
cli.py for its commands."""

import runpy

if __name__ == "__main__":
    _ = runpy.run_module("cli", run_name="__main__")
