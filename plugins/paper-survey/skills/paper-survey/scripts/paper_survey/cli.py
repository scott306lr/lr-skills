"""The commands of survey.py: what each is called, takes, and runs.

What a command works on is positional, DIR first; what adds to it or narrows it is a
flag, even where it takes one of several to do anything. The work, and the wording of
what is said, is in the other modules, except for `init`, which is all about its flags.
Nothing there knows the command line, but for `next_step`, which names a command.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, cast

from paper_survey import (
    atlas,
    atlas_config,
    notes,
    repos,
    s2,
    seed,
    status,
    trace,
    triage,
)
from paper_survey.folder import Survey, SurveyError
from paper_survey.frame import Config, Facet, Thread, Years
from paper_survey.papers import DIRECTIONS, GRADES, IN_SURVEY, LISTED, TO_TRACE
from paper_survey.ranking import DEFAULT_ORDER, ORDERS, Order
from paper_survey.terms import Terms, names
from paper_survey.world import World, next_step, say, warn

if TYPE_CHECKING:
    from collections.abc import Callable


class _Args(Protocol):
    """What the command line gives; each command has its own part of it."""

    run: Callable[[_Args, World], int]
    usage: argparse.ArgumentParser
    dir: Path
    # init
    question: str
    scope: str
    years: Years | None
    target: str
    criteria: list[str] | None
    fields: list[str]
    facets: list[str]
    grades_hold: bool
    threads: list[str]
    # seed, trace
    queries: list[str]
    ids: list[str]
    titles: list[str]
    terms: list[tuple[str, ...]]
    narrow: list[tuple[str, ...]]
    limit: int
    direction: Literal["backward", "forward", "both"]
    max_cite: int
    # show, set-aside
    what: list[str]
    title: tuple[str, ...]
    not_title: tuple[str, ...]
    min_grade: int
    to_read: bool
    by: Order | None
    top: int
    reviewed: bool
    early: bool
    # status
    provenance: bool
    # note, brief, note-find, check-notes, atlas-diff, repos
    web: bool
    check: bool
    focus: str
    texts: list[str]
    page: Path


def _words(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


def _names(text: str) -> tuple[str, ...]:
    try:
        return names(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _count(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        msg = f"want a number from 1 up, got {text!r}"
        raise argparse.ArgumentTypeError(msg)
    return int(text)


def _years(text: str) -> Years:
    try:
        return Years.read(text)
    except ValueError as e:
        msg = f"want years such as 2019-, -2022 or 2018-2022, got {text!r}"
        raise argparse.ArgumentTypeError(msg) from e


# -- init ----------------------------------------------------------------------------
def _split(spec: str, mark: str) -> tuple[str, str | None]:
    """What stands before the mark and after it: None when there is no mark, which
    leaves that part as it is, and "" when there is nothing after it."""
    name, marked, rest = spec.partition(mark)
    return name.strip(), rest.strip() if marked else None


def _extended(config: Config, args: _Args) -> Config:
    """`config` with what the flags add to it. A repeated name replaces."""
    errors: list[str] = []
    fields = dict(config.fields)
    for spec in args.fields:
        name, help_text = _split(spec, ":")
        if not name:
            errors.append(f"--field {spec!r}: want NAME[:HELP]")
        old = fields.pop(name, "")  # a replaced field moves to the end
        fields[name] = old if help_text is None else help_text
    facets = dict(config.facets)
    for spec in args.facets:
        name, rest = _split(spec, "=")
        values, rule = _split(rest or "", ":")
        if not name or not _words(values):
            errors.append(f"--facet {spec!r}: want NAME=VALUE,VALUE[:RULE]")
        if rule is None:
            rule = facets[name].rule if name in facets else ""
        facets[name] = Facet(_words(values), rule)
    threads = dict(config.threads)
    for spec in args.threads:
        tid, rest = _split(spec, ":")
        name, sub = _split(rest or "", ":")
        # An ID goes into lines where a space, '#' and '-' have a meaning.
        if not re.fullmatch(r"\w[\w.-]*", tid):
            form = "ID:NAME[:SUBTITLE], ID of letters and digits"
            errors.append(f"--thread {spec!r}: want {form}")
        was = threads.get(tid, Thread(tid))
        threads[tid] = replace(
            was,
            name=was.name if rest is None else name or tid,
            sub=was.sub if sub is None else sub,
        )
    if errors:
        raise SurveyError("\n".join([*errors, "nothing written"]))
    return Config(
        question=args.question or config.question,
        scope=args.scope or config.scope,
        years=config.years if args.years is None else args.years,
        target=args.target or config.target,
        criteria=config.criteria
        if args.criteria is None
        else tuple(text for spec in args.criteria if (text := spec.strip())),
        fields=fields,
        facets=facets,
        threads=threads,
    )


def _init(args: _Args, world: World) -> int:
    says_aims = args.question or args.scope or args.target or args.criteria is not None
    survey = Survey.init(
        args.dir,
        world,
        lambda config: _extended(config, args),
        reworded=args.grades_hold,
    )
    if args.grades_hold and not says_aims:
        survey.hold_grades()
    config = survey.config
    say(f"survey: {args.dir}")
    say(f"  question: {config.question or '(unset)'}")
    say(f"  scope: {config.scope or '(unset)'}")
    if config.years != Years():
        found = f"; {len(survey.outside)} paper(s) found are from outside them"
        say(f"  years: {config.years.text}{found if survey.papers else ''}")
    say(f"  target: {config.target or '(unset)'}")
    for criterion in config.criteria or ("(unset)",):
        say(f"  criterion: {criterion}")
    for name, help_text in config.fields.items():
        say(f"  field {name}" + (f": {help_text}" if help_text else ""))
    for name, facet in config.facets.items():
        rule = f" ({facet.rule})" if facet.rule else ""
        say(f"  facet {name}: {', '.join(facet.values)}{rule}")
    for tid, thread in config.threads.items():
        sub = f" ({thread.sub})" if thread.sub else ""
        say(f"  thread {tid}: {thread.name}{sub}")
    if not survey.papers:
        both = "--query", "...", "--terms", "..."
        say(next_step("finds papers", "seed", args.dir, *both))
    elif survey.to_regrade or args.years is not None:
        status.say_search(survey)
    return 0


# -- the other commands --------------------------------------------------------------
def _seed(args: _Args, world: World) -> int:
    if not (args.queries or args.ids or args.titles or args.terms or args.narrow):
        args.usage.error("give at least one --query, --terms, --id or --title")
    if len(args.terms) > 1 or len(args.narrow) > len(args.terms):
        wanted = "one --terms, with all the names of one thing and commas between them"
        args.usage.error(f"give {wanted}, and at most one --narrow with it")
    terms = Terms(*args.terms, *args.narrow) if args.terms else None
    survey = _open(args, world)
    client = s2.S2(world, survey.files.cache)
    done = seed.seed(
        survey, client, args.ids, args.titles, args.queries, args.limit, terms
    )
    seed.complete_dates(survey, world)
    return done


def _trace(args: _Args, world: World) -> int:
    survey = _open(args, world)
    done = trace.trace(
        survey, world, args.direction, args.ids, args.limit, args.max_cite
    )
    seed.complete_dates(survey, world)
    return done


def _show(args: _Args, world: World) -> int:
    view = triage.view_named(args.what)
    if args.by and view in triage.OWN_ORDER:
        args.usage.error(f"{view} has an order of its own, so leave out --by")
    only = triage.Filter(
        title=args.title,
        not_title=args.not_title,
        min_grade=args.min_grade,
        to_read=args.to_read,
        top=args.top,
    )
    if not view:
        if args.by or only != triage.Filter():
            args.usage.error("the flags narrow a view, and ids need none")
        return triage.show_papers(_open(args, world), args.what)
    return triage.show(_open(args, world), view, only, args.by or DEFAULT_ORDER)


def _note(args: _Args, world: World) -> int:
    survey = _open(args, world)
    papers = survey.find_all(args.ids) or survey.graded(IN_SURVEY)
    return notes.scaffold(survey, papers)


def _status(args: _Args, world: World) -> int:
    survey = _open(args, world)
    code = status.status(survey, provenance=args.provenance)
    if args.provenance:
        notes.say_links(survey)
    return code


def _brief(args: _Args, world: World) -> int:
    if [bool(args.threads), args.web, args.check].count(True) != 1:
        args.usage.error("give one of THREAD, --web and --check")
    survey = _open(args, world)
    if args.web:
        return notes.web_brief(survey, args.focus)
    if args.check:
        return notes.check_brief(survey, args.focus)
    return notes.reader_brief(survey, args.threads, args.focus)


def _open(args: _Args, world: World) -> Survey:
    return Survey.open(args.dir, world)


def parser() -> argparse.ArgumentParser:
    """The whole command line. What it returns has the function to run as `run`."""
    ap = argparse.ArgumentParser(
        prog="survey.py",
        usage="survey.py COMMAND DIR ...",
        formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=18),
        description="Survey a research field. DIR is the folder of the survey.",
        epilog=(
            "Exit code: 0 done; 1 not done, or something to mend, and the message says "
            "what; 2 not a command line this program takes. A 'next:' line is the "
            "command to go on with."
        ),
        allow_abbrev=False,
    )
    commands = ap.add_subparsers(
        title="commands, in the order of a survey", metavar="COMMAND", required=True
    )

    def add(
        name: str,
        takes: str,
        run: Callable[[_Args, World], int],
        does: str,
        more: str = "",
    ) -> argparse.ArgumentParser:
        p = commands.add_parser(
            name,
            # argparse would put the flags first, and one that takes several values
            # would then swallow DIR.
            usage=f"survey.py {name} {takes}".rstrip(),
            help=does,
            description=f"{does[0].upper()}{does[1:]}. {more}",
            allow_abbrev=False,
        )
        p.set_defaults(run=run, usage=p)
        if takes.startswith("DIR"):
            _ = p.add_argument("dir", metavar="DIR", type=Path)
        return p

    _ = add(
        "check",
        "",
        lambda _, world: s2.check(world),
        "say whether the Semantic Scholar key works",
    )

    p = add(
        "init",
        "DIR [flags]",
        _init,
        "create a survey, or add to its question and threads",
        (
            "Run it again to add or replace. What you leave out stays as it is, and so "
            "does the part in [] of a value; a colon with nothing after it clears that."
        ),
    )
    _ = p.add_argument("--question", default="", help="what the survey answers")
    _ = p.add_argument(
        "--scope", default="", help="what is in and what is out; lists to grade show it"
    )
    _ = p.add_argument(
        "--years",
        type=_years,
        metavar="YEARS",
        help=(
            "from when papers belong, as in 2019-, -2022 or 2018-2022, and '' for no "
            "limit: others take no grade and are not traced, but for those that seed "
            "--id names and those without a year; make the searches again when you "
            "change them"
        ),
    )
    _ = p.add_argument("--target", default="", help="what the survey serves")
    _ = p.add_argument(
        "--criterion",
        dest="criteria",
        action="append",
        metavar="TEXT",
        help=(
            "what makes a paper matter to you, to grade it by; lists to grade show it "
            "(repeatable: give them all, as they replace those from before)"
        ),
    )
    _ = p.add_argument(
        "--grades-hold",
        action="store_true",
        help=(
            "with a new --question, --scope, --target or --criterion: it means the "
            "same as before, and puts no grade in doubt; without: every grade that "
            "show DIR regrade lists holds"
        ),
    )
    _ = p.add_argument(
        "--thread",
        dest="threads",
        action="append",
        default=[],
        metavar="ID:NAME[:SUBTITLE]",
        help="a sub-topic, which gets a reader and a lane of the atlas (repeatable)",
    )
    _ = p.add_argument(
        "--field",
        dest="fields",
        action="append",
        default=[],
        metavar="NAME[:HELP]",
        help="a question every note answers in words (repeatable)",
    )
    _ = p.add_argument(
        "--facet",
        dest="facets",
        action="append",
        default=[],
        metavar="NAME=VALUE,VALUE[:RULE]",
        help=(
            "a question every note answers with one of these values, and how to choose "
            "(repeatable)"
        ),
    )

    p = add(
        "seed",
        "DIR (--query WORDS | --terms NAMES | --id ID | --title TITLE) ... [flags]",
        _seed,
        "bring in papers by searches, by id or by title",
        (
            "What S2 answers is kept, so the same command goes on after a stop. Only "
            "--terms asks again on another day, and then brings what is new since."
        ),
    )
    _ = p.add_argument(
        "--query",
        dest="queries",
        action="append",
        default=[],
        metavar="WORDS",
        help=(
            "a search of titles and abstracts; 2 to 4 words return papers up to the "
            "limit, and a long phrase next to none (repeatable)"
        ),
    )
    _ = p.add_argument(
        "--terms",
        action="append",
        type=_names,
        default=[],
        metavar="NAME, NAME",
        help=(
            "one wide search: of all papers that have one of these names of a thing in "
            "the title or abstract, the 1000 most cited and the 1000 newest; it goes "
            "by the stems of words, so 'drafter' brings every draft; other names than "
            "the last time take back what only those brought and nobody judged"
        ),
    )
    _ = p.add_argument(
        "--narrow",
        action="append",
        type=_names,
        default=[],
        metavar="NAME, NAME",
        help=(
            "with --terms that are too wide: bring only papers that also have one of "
            "these names; left out unless that brings more of what the queries found"
        ),
    )
    _ = p.add_argument(
        "--id",
        dest="ids",
        action="append",
        default=[],
        metavar="ID",
        help=(
            "a must-include paper by arXiv id, DOI, link to either or S2 id "
            "(repeatable); lists mark it, no rule sets it aside, and it may be from "
            "any year"
        ),
    )
    _ = p.add_argument(
        "--title",
        dest="titles",
        action="append",
        default=[],
        metavar="TITLE",
        help=(
            "a paper that another one names; it is graded like any other, and looking "
            "it up counts as no search (repeatable)"
        ),
    )
    _ = p.add_argument(
        "--limit", type=_count, default=40, metavar="N", help="papers per query (40)"
    )

    p = add(
        "show",
        "DIR (VIEW [flags] | ID ...)",
        _show,
        f"list papers: {', '.join(triage.VIEWS)}; or by ID, with their abstracts",
        (
            "Of each paper a list has when it first came out, be it as a preprint, "
            "and '?' when nobody knows; how many papers cite it, and as 'cites here' "
            "how many of those in the survey; its grade; how deep somebody read it, "
            "from p0, not even its title, to p1, its abstract at most, and p2 and p3; "
            "and its thread. "
            "The survey is listed as --by says. In the "
            "frontier and left-out a paper comes first when it is tied to the survey, "
            "or reads like the papers you graded 3 and up and unlike those you graded "
            "lower. The hubs come by how many papers in the survey cite them. "
            "Regrade starts with those whose grade is likeliest to change: the last of "
            "that order from the survey and the first of it from those left out, in "
            "turn."
        ),
    )
    _ = p.add_argument(
        "what",
        nargs="+",
        metavar="VIEW",
        help="; ".join(f"{view}: {what}" for view, what in triage.VIEWS.items()),
    )
    _ = p.add_argument(
        "--min-grade",
        type=int,
        choices=GRADES,
        default=0,
        metavar="N",
        help="only papers of grade N and up",
    )
    _ = p.add_argument(
        "--by",
        choices=ORDERS,
        help=(
            f"the order of the survey, {DEFAULT_ORDER} unless you say: "
            + "; ".join(f"{order}, by {what}" for order, what in ORDERS.items())
        ),
    )
    _ = p.add_argument(
        "--to-read", action="store_true", help="only papers nobody has read in depth"
    )
    _ = p.add_argument(
        "--title",
        type=_words,
        default=(),
        metavar="WORD,WORD",
        help="only titles with one of these",
    )
    _ = p.add_argument(
        "--not-title",
        type=_words,
        default=(),
        metavar="WORD,WORD",
        help="no titles with one of these",
    )
    _ = p.add_argument(
        "--top",
        type=_count,
        default=LISTED,
        metavar="N",
        help=f"the first N ({LISTED})",
    )

    _ = add(
        "triage",
        "DIR < LINES",
        lambda args, world: triage.triage(_open(args, world), world.read_input()),
        "record grades from standard input",
        (
            f"One line per paper: {triage.LINE}. ID may be the start of one. GRADE is "
            "how much the paper matters to the question, from 1 (off topic) to 5 "
            f"(answers it). From {IN_SURVEY} up it is in the survey, and from "
            f"{TO_TRACE} up trace follows its citations. '-' leaves a part as it is. "
            "A list of the frontier ends with the ID that stands for all of its papers "
            "that have no line of their own. When a line is wrong nothing is recorded, "
            "and the others get an ID, so that you need not send them again."
        ),
    )

    p = add(
        "set-aside",
        "DIR [--reviewed | --early]",
        lambda args, world: triage.set_aside(
            _open(args, world), reviewed=args.reviewed, early=args.early
        ),
        "leave the rest of the frontier unread, once it holds next to nothing",
        (
            "It may go after enough papers in a row, read from the top, without one of "
            f"grade {TO_TRACE} and up, or of {IN_SURVEY} and up where few have a "
            f"{TO_TRACE}; status says how many are enough. The rest gets grade 1, "
            "and the coverage that status reports says what that rests on. "
            "Must-includes stay, and so do papers that someone has read."
        ),
    )
    how = p.add_mutually_exclusive_group()
    _ = how.add_argument(
        "--reviewed",
        action="store_true",
        help="you read every title that is left, so they count as read",
    )
    _ = how.add_argument(
        "--early",
        action="store_true",
        help=(
            "do not wait for enough in a row, as when the human wants a small survey; "
            "the coverage then says so"
        ),
    )

    p = add(
        "trace",
        "DIR [flags]",
        _trace,
        "follow the citations of the papers that matter most, both ways",
        (
            f"Traces the papers of grade {TO_TRACE} and up that were not traced yet, "
            "and asks Crossref and arXiv for the reference lists that S2 lacks, also "
            "for those they did not answer for before. One run is one round."
        ),
    )
    _ = p.add_argument(
        "--from",
        dest="ids",
        nargs="+",
        default=[],
        metavar="ID",
        help="only these papers, even if traced before or cited by very many",
    )
    _ = p.add_argument("--direction", choices=[*DIRECTIONS, "both"], default="both")
    _ = p.add_argument(
        "--max-cite",
        type=int,
        default=trace.MAX_CITE,
        metavar="N",
        help=(
            "pass over papers that more than N cite, as their citers are off-topic "
            f"({trace.MAX_CITE})"
        ),
    )
    _ = p.add_argument(
        "--limit",
        type=_count,
        default=1000,
        metavar="N",
        help="papers per source and direction (1000)",
    )

    p = add(
        "status",
        "DIR [flags]",
        _status,
        "say where the survey stands and what comes next",
    )
    _ = p.add_argument(
        "--provenance", action="store_true", help="also the coverage, for the summary"
    )

    p = add(
        "dupes",
        "DIR [--apart ID ID ...]",
        lambda args, world: triage.dupes(_open(args, world), args.ids),
        "report papers that are one work, or may be",
    )
    _ = p.add_argument(
        "--apart",
        dest="ids",
        nargs="+",
        default=(),
        metavar="ID",
        help="these are works of their own, so do not report them as a group again",
    )
    p = add(
        "merge",
        "DIR [ID ID ...]",
        lambda args, world: triage.merge(_open(args, world), args.ids),
        "fold records of one work into one paper",
        "Without ids it folds the groups that dupes is certain of.",
    )
    _ = p.add_argument(
        "ids", nargs="*", metavar="ID", help="the paper to keep, then the others"
    )

    p = add(
        "note",
        "DIR [ID ...]",
        _note,
        "make an empty note for each paper to read in depth",
    )
    _ = p.add_argument(
        "ids", nargs="*", metavar="ID", help="papers; without any, all in the survey"
    )
    p = add(
        "brief",
        "DIR (THREAD ... | --web | --check) [--focus TEXT]",
        _brief,
        "print the prompt for one reader",
        "It covers the notes of these threads that are not read in depth yet.",
    )
    _ = p.add_argument("threads", nargs="*", metavar="THREAD")
    _ = p.add_argument(
        "--web", action="store_true", help="for sources that are no papers, instead"
    )
    _ = p.add_argument(
        "--check", action="store_true", help="for one who checks the summary, instead"
    )
    _ = p.add_argument(
        "--focus",
        default="",
        metavar="TEXT",
        help="what matters most; a note answers it only in a --field of init",
    )
    _ = add(
        "note-set",
        "DIR < LINES",
        lambda args, world: notes.set_fields(_open(args, world), world.read_input()),
        "edit the frontmatter of notes from standard input",
        f"One line per note: {notes.EDIT}, as in: smith2025fast pass=2 thread=A",
    )
    p = add(
        "note-find",
        "DIR TEXT ...",
        lambda args, world: notes.find(_open(args, world), args.texts),
        "look up the KEY of a note by method name or title",
    )
    _ = p.add_argument("texts", nargs="+", metavar="TEXT")
    p = add(
        "check-notes",
        "DIR [KEY ...]",
        lambda args, world: notes.check(_open(args, world), args.texts),
        "check that every note is read and complete, and record what was read",
    )
    _ = p.add_argument("texts", nargs="*", metavar="KEY", help="only these notes")

    p = add(
        "atlas",
        "DIR",
        lambda args, world: atlas.atlas(_open(args, world), world),
        "build the interactive map",
        (
            "It holds every paper in the survey, read or not, on a timeline and in a "
            "ranked list. A higher grade makes a larger mark, and the page opens at "
            f"grade {TO_TRACE} and up. The command says which of the other views are "
            "still missing, and how to fill them."
        ),
    )
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    p.epilog = atlas_config.FORMAT
    p = add(
        "atlas-diff",
        "DIR PAGE",
        lambda args, world: atlas.diff(_open(args, world), args.page),
        "say what the map would change in a published copy",
    )
    _ = p.add_argument("page", metavar="PAGE", type=Path, help="the copy, as HTML")

    p = add(
        "repos",
        "REPO ...",
        lambda args, world: repos.repos(world, args.texts),
        "print live facts about code repos and models",
    )
    _ = p.add_argument(
        "texts", nargs="+", metavar="REPO", help="a GitHub or Hugging Face link"
    )
    return ap


def main(argv: list[str], world: World) -> int:
    """Run one command. Returns the exit code."""
    args = cast("_Args", cast("object", parser().parse_args(argv)))
    try:
        return args.run(args, world)
    except SurveyError as e:
        warn(str(e))
    except s2.S2Error as e:
        warn(f"stopped: {e}")
        warn(next_step("goes on from there, as what is done is kept", *argv))
    return 1


def _run() -> int:
    """Run the command that was typed. When what reads its output stops early, as `head`
    does, it ends without a traceback, and with 1, as it may not have been done."""
    try:
        code = main(sys.argv[1:], World())
        _ = sys.stdout.flush()
    except BrokenPipeError:
        # Python flushes once more as it ends, so give it a place to write to.
        _ = os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(_run())
