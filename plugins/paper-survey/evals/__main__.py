"""The command line: `uv run python -m evals quick`. See README.md."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from evals import frames, grades, program, recall, synergy
from evals.report import Results, compare, report
from evals.run import measure

if TYPE_CHECKING:
    from collections.abc import Sequence

# The runs of a review, each from other known papers, and which reviews there are.
_RUNS = {"quick": (3, synergy.QUICK), "full": (5, ())}


class _Args(Protocol):
    command: str
    records: synergy.Records
    review: str
    dir: Path
    old: Path
    new: Path


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    commands = ap.add_subparsers(dest="command", required=True)
    for name, what in (("quick", "a few small reviews"), ("full", "all reviews")):
        p = commands.add_parser(name, help=f"screen {what} in the order of the program")
        _ = p.add_argument(
            "--records",
            choices=["open", "all"],
            default="open",
            help="all: also those without an abstract",
        )
    p = commands.add_parser("compare", help="compare two files of results")
    _ = p.add_argument("old", type=Path)
    _ = p.add_argument("new", type=Path)
    p = commands.add_parser("sheet", help="papers of a review for Claude to grade")
    _ = p.add_argument("review", choices=list(frames.GRADES))
    _ = commands.add_parser("grades", help="hold the grades against the experts")
    p = commands.add_parser("recall", help="what a finished survey has of a review")
    _ = p.add_argument("review", choices=list(frames.SURVEYS))
    _ = p.add_argument("dir", type=Path, help="the survey, which is only read")
    return ap


def _read(path: Path) -> Results:
    return cast("Results", json.loads(path.read_text(encoding="utf-8")))


def _screen(which: str, records: synergy.Records, cache: Path) -> str:
    """Measure the order of the program on reviews, and keep the results."""
    starts, only = _RUNS[which]
    reviews = synergy.Synergy(cache).reviews(records, only)
    # Files with another name for the same data would not compare.
    some = "quick" if only else "train"
    data = f"SYNERGY+ {synergy.VERSION} {some}, {records} records"
    results = measure(data, reviews, starts)
    # The time keeps apart what the rest does not, such as two changes not committed.
    when = time.strftime("%Y%m%d-%H%M%S")
    label = f"{data}-{results['program']}-{when}"
    slug = "-".join(label.replace("+", " plus ").replace(",", "").split()).lower()
    out = cache / "results" / f"{slug}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    _ = out.write_text(json.dumps(results), encoding="utf-8")
    return f"{report(results)}\n\nResults: {out}"


def _draw(name: str, cache: Path) -> str:
    [review] = synergy.Synergy(cache).reviews("open", [name])
    folder = cache / "grades"
    path = grades.draw(review, frames.GRADES[name], folder)
    return f"Sheet: {path}\nGrades go to: {folder / path.stem}.GRADER.txt"


def main(argv: Sequence[str], cache: Path = synergy.CACHE) -> int:
    """Run a command. The data, the grades and the results are in the folder `cache`."""
    args = cast("_Args", cast("object", parser().parse_args(argv)))
    match args.command:
        case "compare":
            text = compare(_read(args.old), _read(args.new))
        case "sheet":
            text = _draw(args.review, cache)
        case "grades":
            text = grades.report(grades.read(cache / "grades"))
        case "recall":
            experts = synergy.Synergy(cache).experts(args.review)
            text = recall.report(experts, program.read_papers(args.dir))
        case _:
            text = _screen(args.command, args.records, cache)
    _ = sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(main(sys.argv[1:]))
