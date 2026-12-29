"""Judge papers: list them, record what was decided, and fold records of one work."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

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
    from collections.abc import Mapping, Sequence

# -- listing papers ------------------------------------------------------------------
View = Literal["frontier", "maybes", "discarded", "keeps", "core", "hubs"]
VIEWS: Mapping[View, str] = {
    "frontier": "papers nobody has judged yet, the best connected first",
    "maybes": "papers judged maybe, the best connected first",
    "discarded": "papers discarded, the best connected first",
    "keeps": "papers kept, the most relevant first",
    "core": "keeps nobody has read in depth, by relevance and connection",
    "hubs": "papers that keeps cite or are cited by, the best connected first",
}
LINE = "ID RELEVANCE DECISION [THREAD]"
_COLUMNS = {
    "id": "",
    "conn": "how many keeps it cites or is cited by",
    "year": "",
    "cites": "",
    "state": "decision, relevance, reading pass, thread",
    "title": "",
}
_TITLE, _SNIPPET = 110, 240
_SAME_TITLE = 0.9  # how alike two titles are that may name one work


@dataclass(frozen=True)
class Filter:
    """Which papers of a view to list. The words are parts of a title, in upper or
    lower case: one of `title` must be there, and none of `not_title`."""

    title: Sequence[str] = ()
    not_title: Sequence[str] = ()
    min_conn: int = 0
    top: int | None = None


def _ranked(survey: Survey, view: View, ties: Mapping[str, Connection]) -> list[Paper]:
    """The papers of a view. Connection to the keeps is weighted, so that sharing a
    paper everyone cites counts for little (Adamic/Adar): else the canon of the field
    would head every list."""

    def by_connection(papers: list[Paper]) -> list[Paper]:
        return sorted(papers, key=lambda p: (-ties[p.id].weight, -p.cites))

    if view == "frontier":
        return by_connection(survey.frontier)
    if view == "maybes":
        return by_connection(survey.decided("maybe"))
    if view == "discarded":
        return by_connection(survey.decided("discard"))
    if view == "hubs":
        return by_connection([p for p in survey.papers.values() if ties[p.id].keeps])
    keeps = survey.decided("keep")
    if view == "keeps":
        return sorted(keeps, key=lambda p: (-(p.relevance or 0), p.reading_pass))
    # Relevance dominates and connection lifts; the 0.2 keeps a relevant paper that
    # stands alone from vanishing.
    return sorted(
        (p for p in keeps if p.reading_pass < DEEP_READ),
        key=lambda p: -(p.relevance or 3) * (0.2 + ties[p.id].weight),
    )


def _state(p: Paper) -> str:
    """What was decided about a paper so far."""
    parts = [p.decision or "new", str(p.relevance or "-"), f"p{p.reading_pass}"]
    return " ".join([*parts, p.thread] if p.thread else parts)


def _row(survey: Survey, p: Paper, tie: Connection, *, state: bool = True) -> str:
    cells = [survey.short_id(p), str(tie.keeps), str(p.year or "?"), str(p.cites)]
    return "|".join([*cells, *([_state(p)] * state), p.title[:_TITLE]])


def _block(p: Paper, rank: int, tie: Connection) -> str:
    """A paper with what an abstract says of it."""
    authors = p.authors[0].split()[-1] if p.authors and p.authors[0] else "?"
    authors += " et al." if len(p.authors) > 1 else ""
    link = p.url
    if p.doi:
        link = f"https://doi.org/{p.doi}"
    if p.arxiv:
        link = f"https://arxiv.org/abs/{p.arxiv}"
    influential = "?" if p.influential_cites is None else p.influential_cites
    about = " ".join((p.tldr or p.abstract).split()) or "(no abstract)"
    if len(about) > _SNIPPET:
        about = about[:_SNIPPET] + "…"
    return (
        f"### {rank}. {p.title}\n"
        f"- {authors}, {p.year or '?'} · {p.venue or 'preprint'} · {p.cites} cites "
        f"({influential} influential) · conn {tie.keeps}, weighted {tie.weight:.2f}\n"
        f"- id {p.id} · {_state(p)} · via {p.found_via or '?'} · {link}\n"
        f"- {about}\n"
    )


def show(survey: Survey, view: View, only: Filter, *, full: bool) -> int:
    """List the papers of a view: a line for each, or with `full` a paragraph."""
    ties = survey.connections()
    papers = [
        p
        for p in _ranked(survey, view, ties)
        if ties[p.id].keeps >= only.min_conn
        and (not only.title or p.title_has(only.title))
        and not p.title_has(only.not_title)
    ]
    shown = papers[: only.top]
    if survey.config.target:  # what to judge a paper against
        say(f"# target: {survey.config.target}")
    count = f"{len(papers)}, {len(shown)} shown"
    say(f"# {view} ({count}): {VIEWS[view]}")
    state = view != "frontier"  # where nothing is decided
    if shown and not full:
        columns = [c for c in _COLUMNS if state or c != "state"]
        notes = [f"{c}: {_COLUMNS[c]}" for c in columns if _COLUMNS[c]]
        say(f"# {'|'.join(columns)}   ({'; '.join(notes)})")
    for rank, p in enumerate(shown, 1):
        tie = ties[p.id]
        say(_block(p, rank, tie) if full else _row(survey, p, tie, state=state))
    if not shown:
        return 0
    if view == "core":
        choose = "names the ones to read: some of each thread, and the counter-papers"
        say(next_step(choose, "note", survey.dir, "ID"))
    elif view in ("frontier", "maybes", "discarded"):
        say(next_step(f"takes '{LINE}' lines", "triage", survey.dir))
    return 0


# -- recording decisions -------------------------------------------------------------
def _judgement(survey: Survey, line: str) -> tuple[str, Triage]:
    """What one line says, and of which paper. Raises SurveyError with every problem."""
    match line.split():
        case [token, relevance, decision, *rest] if len(rest) <= 1:
            pass
        case _:
            msg = f"want '{LINE}', got {line.strip()!r}"
            raise SurveyError(msg)
    # "-" leaves that part as it is.
    thread = next((t for t in rest if t != "-"), None)
    errors: list[str] = []
    pid = ""
    try:
        pid = survey.find(token).id
    except SurveyError as e:
        errors.append(str(e))
    if relevance not in {"-", *map(str, RELEVANCES)}:
        errors.append(f"relevance must be 1-5 (5 = core) or -, got {relevance!r}")
    if decision not in {"-", *DECISIONS}:
        errors.append(f"decision must be {', '.join(DECISIONS)} or -, got {decision!r}")
    if thread and (problem := survey.config.no_thread(thread)):
        errors.append(problem)
    if errors:
        raise SurveyError("; ".join(errors))
    return pid, Triage(
        relevance=None if relevance == "-" else int(relevance),
        decision=next((d for d in DECISIONS if d == decision), None),
        thread=thread,
    )


def triage(survey: Survey, text: str) -> int:
    """Record the decisions in `text`, a line each ('#' starts a comment). When one is
    wrong none is recorded, so that the same text can be corrected and sent again."""
    judgements: list[tuple[str, Triage]] = []
    errors: list[str] = []
    for n, line in enumerate(text.splitlines(), 1):
        if said := line.partition("#")[0].strip():
            try:
                judgements.append(_judgement(survey, said))
            except SurveyError as e:
                errors.append(f"line {n}: {e}")
    if errors:
        raise SurveyError("\n".join([*errors, "nothing recorded"]))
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
            say(f"  {_row(survey, p, ties[p.id])}")
        return [survey.short_id(p) for p in same.papers]

    certain = survey.duplicates()
    say(f"# {len(certain)} group(s) with one arXiv id, DOI, or title and year")
    for same in certain:
        _ = report(same)
    if certain:
        say(next_step("folds each of these groups into one", "merge", survey.dir))
    known = [{p.id for p in same.papers} for same in certain]
    alike = [
        pair
        for pair in survey.similar_titles(_SAME_TITLE)
        if not any({p.id for p in pair.papers} <= group for group in known)
    ]
    say(f"# {len(alike)} pair(s) with nearly the same title: check each")
    for pair in alike:
        ids = report(pair)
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
    if groups:
        names = "names a work that has two notes now, as these are left alone"
        say(next_step(names, "check-notes", survey.dir))
    else:
        say("nothing to fold: no papers are certain to be one work")
    return 0
