#!/usr/bin/env python3
"""The one program of the skill: `survey.py COMMAND DIR ...`. See
paper_survey/cli.py for its commands."""

import runpy

if __name__ == "__main__":
    _ = runpy.run_module("paper_survey.cli", run_name="__main__")
