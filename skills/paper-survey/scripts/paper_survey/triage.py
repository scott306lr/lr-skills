"""Judge papers: list them, record what was decided, and fold records of one work."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from paper_survey import notes
from paper_survey.folder import (
    DECISIONS,
    DEEP_READ,
    RELEVANCES,
    Connection,
    Duplicates,
    Paper,
    Survey,
    SurveyError,
    Triage,
)
from paper_survey.status import say_search
from paper_survey.world import next_step, say

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

# -- listing papers ------------------------------------------------------------------
View = Literal["frontier", "maybes", "discarded", "keeps", "core", "hubs"]
# The columns of a list. `weight` is for one that goes by it.
_PLAIN = ("id", "conn", "year", "cites", "state", "title")
_WEIGHED = ("id", "conn", "weight", "year", "cites", "state", "title")


@dataclass(frozen=True)
class _Listing:
    """What a view is: its papers, their order in words and as a sort key, and the
    columns, among which is what the order goes by."""

    what: str
    papers: Callable[[Survey, Mapping[str, Connection]], list[Paper]]
    by: str
    key: Callable[[Paper, Connection], tuple[float, ...]]
    columns: tuple[str, ...]
    cited_only: bool = False  # whether only keeps that cite a paper are ties to it

    @property
    def about(self) -> str:
        return f"{self.what}, by {self.by}"


def _by_weight(p: Paper, tie: Connection) -> tuple[float, ...]:
    """The order of what waits for a judgement. The weight is there so that sharing a
    paper everyone cites counts for little (Adamic/Adar): else the canon of the field
    would head every list."""
    return -tie.weight, -p.cites


# Relevance dominates the core and connection lifts; the first number keeps a relevant
# paper that stands alone from vanishing. The second is the relevance of an unrated one.
_ALONE, _UNRATED = 0.2, 3

VIEWS: Mapping[View, _Listing] = {
    "frontier": _Listing(
        what="papers nobody has judged yet",
        papers=lambda survey, _: survey.frontier,
        by="weight",
        key=_by_weight,
        columns=("id", "conn", "weight", "year", "cites", "title"),
    ),
    "maybes": _Listing(
        what="papers judged maybe",
        papers=lambda survey, _: survey.decided("maybe"),
        by="weight",
        key=_by_weight,
        columns=_WEIGHED,
    ),
    "discarded": _Listing(
        what="papers discarded",
        papers=lambda survey, _: survey.decided("discard"),
        by="weight",
        key=_by_weight,
        columns=_WEIGHED,
    ),
    "keeps": _Listing(
        what="papers kept",
        papers=lambda survey, _: survey.decided("keep"),
        by="relevance, the least read first",
        key=lambda p, _: (-(p.relevance or 0), p.reading_pass),
        columns=_PLAIN,
    ),
    "core": _Listing(
        what="keeps nobody has read in depth",
        papers=lambda survey, _: [
            p for p in survey.decided("keep") if p.reading_pass < DEEP_READ
        ],
        by=f"relevance ({_UNRATED} if unrated) x ({_ALONE} + weight)",
        key=lambda p, tie: (-(p.relevance or _UNRATED) * (_ALONE + tie.weight),),
        columns=_WEIGHED,
    ),
    "hubs": _Listing(
        what="what the keeps build on: the papers they cite",
        papers=lambda survey, ties: [
            p for p in survey.papers.values() if ties[p.id].keeps
        ],
        by="conn",
        key=lambda p, tie: (-tie.keeps, -p.cites),
        columns=_PLAIN,
        cited_only=True,
    ),
}
LINE = "ID RELEVANCE DECISION [THREAD]"
_TITLE = 110
_SAME_TITLE = 0.9  # how alike two titles are that may name one work


@dataclass(frozen=True)
class Filter:
    """Which papers of a view to list. The words are parts of a title, in upper or
    lower case: one of `title` must be there, and none of `not_title`."""

    title: Sequence[str] = ()
    not_title: Sequence[str] = ()
    min_conn: int = 0
    top: int | None = None


def _state(p: Paper) -> str:
    """What was decided about a paper so far."""
    parts = [p.decision or "new", str(p.relevance or "-"), f"p{p.reading_pass}"]
    return " ".join([*parts, p.thread] if p.thread else parts)


def _mark(survey: Survey, p: Paper) -> str:
    """What stands before the title of a paper that the human named."""
    return "[must-include] " if p in survey.must_include.values() else ""


def _legend(listing: _Listing) -> str:
    """What the columns are, where the name of one does not say it."""
    ties = "cite it" if listing.cited_only else "it cites or is cited by"
    meanings = {
        "conn": f"how many keeps {ties}",
        "weight": "conn, with a tie worth less the more its cited paper is cited",
        "state": "decision, relevance, reading pass, thread",
    }
    told = "; ".join(f"{c}: {meanings[c]}" for c in listing.columns if c in meanings)
    return f"{'|'.join(listing.columns)}   ({told})"


def _row(survey: Survey, p: Paper, tie: Connection, columns: Collection[str]) -> str:
    cells = {
        "id": survey.short_id(p),
        "conn": str(tie.keeps),
        "weight": f"{tie.weight:.2f}",
        "year": str(p.year or "?"),
        "cites": str(p.cites),
        "state": _state(p),
        "title": _mark(survey, p) + p.title[:_TITLE],
    }
    return "|".join(cells[column] for column in columns)


def _block(survey: Survey, p: Paper, rank: int, tie: Connection) -> str:
    """A paper with its abstract."""
    authors = p.authors[0].split()[-1] if p.authors and p.authors[0] else "?"
    authors += " et al." if len(p.authors) > 1 else ""
    link = p.url
    if p.doi:
        link = f"https://doi.org/{p.doi}"
    if p.arxiv:
        link = f"https://arxiv.org/abs/{p.arxiv}"
    influential = "?" if p.influential_cites is None else p.influential_cites
    about = " ".join((p.abstract or p.tldr).split()) or "(no abstract)"
    return (
        f"### {rank}. {_mark(survey, p)}{p.title}\n"
        f"- {authors}, {p.year or '?'} · {p.venue or 'preprint'} · {p.cites} cites "
        f"({influential} influential) · conn {tie.keeps}, weight {tie.weight:.2f}\n"
        f"- id {p.id} · {_state(p)} · via {p.found_via or '?'} · {link}\n"
        f"- {about}\n"
    )


def show(survey: Survey, view: View, only: Filter, *, full: bool) -> int:
    """List the papers of a view: a line for each, or with `full` a paragraph."""
    listing = VIEWS[view]
    ties = survey.connections(cited_only=listing.cited_only)
    papers = [
        p
        for p in sorted(
            listing.papers(survey, ties), key=lambda p: listing.key(p, ties[p.id])
        )
        if ties[p.id].keeps >= only.min_conn
        and (not only.title or p.title_has(only.title))
        and not p.title_has(only.not_title)
    ]
    shown = papers[: only.top]
    config = survey.config
    for name, text in (("scope", config.scope), ("target", config.target)):
        if text:  # what to judge a paper against
            say(f"# {name}: {' '.join(text.split())}")
    count = f"{len(papers)}, {len(shown)} shown"
    say(f"# {view} ({count}): {listing.about}")
    if shown and not full:
        say(f"# {_legend(listing)}")
    for rank, p in enumerate(shown, 1):
        tie = ties[p.id]
        say(
            _block(survey, p, rank, tie)
            if full
            else _row(survey, p, tie, listing.columns)
        )
    if not shown:
        return 0
    if view == "core":
        choose = "names the ones to read: some of each thread, and the counter-papers"
        say(next_step(choose, "note", survey.dir, "ID"))
    elif view in ("frontier", "maybes", "discarded"):
        say(next_step(f"takes '{LINE}' lines", "triage", survey.dir))
    return 0


# -- recording decisions -------------------------------------------------------------
def _judgement(survey: Survey, line: str) -> tuple[str, Triage, list[str]]:
    """What one line says, of which paper, and every problem with it but for a thread
    that the survey does not have."""
    match line.split():
        case [token, relevance, decision, *rest] if len(rest) <= 1:
            pass
        case _:
            return "", Triage(), [f"want '{LINE}', got {line.strip()!r}"]
    problems: list[str] = []
    pid = ""
    try:
        pid = survey.find(token).id
    except SurveyError as e:
        problems.append(str(e))
    # "-" leaves that part as it is.
    if relevance not in {"-", *map(str, RELEVANCES)}:
        problems.append(f"relevance must be 1-5 (5 = core) or -, got {relevance!r}")
    if decision not in {"-", *DECISIONS}:
        known = ", ".join(DECISIONS)
        problems.append(f"decision must be {known} or -, got {decision!r}")
    said = Triage(
        relevance=next((r for r in RELEVANCES if str(r) == relevance), None),
        decision=next((d for d in DECISIONS if d == decision), None),
        thread=next((t for t in rest if t != "-"), None),
    )
    return pid, said, problems


def triage(survey: Survey, text: str) -> int:
    """Record the decisions in `text`, a line each ('#' starts a comment). When one is
    wrong none is recorded, so that the same text can be corrected and sent again."""
    judgements: list[tuple[str, Triage]] = []
    errors: list[str] = []
    missing: dict[str, None] = {}  # threads, each once however many lines name it
    for n, line in enumerate(text.splitlines(), 1):
        if written := line.partition("#")[0].strip():
            pid, said, problems = _judgement(survey, written)
            if said.thread and (unknown := survey.config.no_thread(said.thread)):
                problems.append(unknown)
                missing[said.thread] = None
            if problems:
                errors.append(f"line {n}: {'; '.join(problems)}")
            else:
                judgements.append((pid, said))
    if errors:
        steps = map(survey.step_to_define, missing)
        raise SurveyError("\n".join([*errors, "nothing recorded", *steps]))
    if not judgements:
        msg = f"nothing to record: write a '{LINE}' line per paper to standard input"
        raise SurveyError(msg)
    _ = survey.triage(judgements)
    counts = Counter(t.decision or "as it was" for _, t in judgements)
    tally = ", ".join(f"{n} {decision}" for decision, n in sorted(counts.items()))
    say(f"recorded {len(judgements)} paper(s): {tally}")
    say_search(survey)
    return 0


def discard_rest(
    survey: Survey,
    max_conn: int | None,
    not_title: Sequence[str],
    *,
    reviewed: bool,
    dry_run: bool,
) -> int:
    """Discard the frontier papers tied to few keeps, or with no `max_conn` all."""
    gone = survey.discard_rest(
        max_keeps=max_conn, spare=not_title, reviewed=reviewed, dry_run=dry_run
    )
    if dry_run:
        left = len(survey.frontier) - len(gone)
        say(f"would discard {len(gone)} paper(s), and leave {left} to judge")
        return 0
    say(f"discarded {len(gone)} paper(s)")
    say_search(survey)
    return 0


# -- records of one work -------------------------------------------------------------
def dupes(survey: Survey) -> int:
    """Report the papers that are one work, and those that may be."""
    ties = survey.connections()

    def report(same: Duplicates) -> list[str]:
        say(f"{same.reason}:")
        for p in same.papers:
            say(f"  {_row(survey, p, ties[p.id], _PLAIN)}")
        return [survey.short_id(p) for p in same.papers]

    certain = survey.duplicates()
    say(f"# {len(certain)} group(s) with one arXiv id, DOI, or title and year")
    for same in certain:
        _ = report(same)
    if certain:
        say(next_step("folds each of these groups into one", "merge", survey.dir))
    alike = survey.look_alikes(_SAME_TITLE)
    say(f"# {len(alike)} group(s) that may be one work by their titles: check each")
    for same in alike:
        ids = report(same)
        say(next_step("if they are one work", "merge", survey.dir, *ids))
    return 0


def merge(survey: Survey, tokens: Sequence[str]) -> int:
    """Fold papers into the first one named. When none is named, fold every group that
    `dupes` is certain of."""
    if tokens:
        keep = survey.find(tokens[0])
        others = [p for p in survey.find_all(tokens) if p.id != keep.id]
        if not others:
            msg = "name the paper to keep and then the ones to fold into it"
            raise SurveyError(msg)
        groups = [(keep, others)]
    else:
        groups = [(d.papers[0], list(d.papers[1:])) for d in survey.duplicates()]
    for into, others in groups:
        survey.merge(into.id, [p.id for p in others])
        keep = survey.find(into.id)  # an earlier group may have folded it
        say(f"folded {len(others)} into {survey.short_id(keep)} ({keep.title})")
    if not groups:
        say("nothing to fold: no papers are certain to be one work")
    if notes.shared(survey, notes.read_notes(survey)):
        names = "names the work that has two notes, as a merge leaves these alone"
        say(next_step(names, "check-notes", survey.dir))
    return 0
