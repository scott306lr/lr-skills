"""Trace the citations of papers: the step that widens the survey.

  backward: papers the sources CITE      (their references: foundations)
  forward:  papers that CITE the sources (who built on them: latest progress)

What it finds waits on the frontier for triage. Citations are recorded both ways, so
that candidates can be ranked by how many papers in the survey they are tied to.

S2 often has no references yet for a fresh arXiv preprint (referenceCount 0).
What such sources cite comes from `references.bibliographies`, once all that S2 has is
entered. The summary counts the sources that had no references either way.

A source that arXiv did not answer for is marked as traced too, so that the survey
can converge on a machine that arXiv never answers; the summary ends with the
command that asks again.

A run goes on record as a round if a source was traced for the first time, or a new
citation came up.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from paper_survey.folder import (
    DIRECTIONS,
    TO_TRACE,
    Answer,
    SurveyError,
)
from paper_survey.references import bibliographies
from paper_survey.s2 import S2, Links, S2Error
from paper_survey.status import say_search, titles_in_brackets
from paper_survey.world import next_step, say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paper_survey.folder import Direction, ListState, OpenRound, Paper, Survey
    from paper_survey.s2 import S2Paper
    from paper_survey.world import World


def _say_lists(survey: Survey, closed: OpenRound) -> None:
    """Say where the references were from that S2 does not have, which papers have none,
    and how to ask again for those that nobody answered for."""

    def those(state: ListState) -> list[Paper]:
        return [p for p in closed.backward if p.reference_list == state]

    from_arxiv, lost, unanswered = those("arXiv"), those("none"), those("unanswered")
    if without := len(from_arxiv) + len(lost) + len(unanswered):
        say(
            f"  S2 has no reference list for {without} of the traced papers, as many",
            f"publishers withhold theirs, and arXiv had {len(from_arxiv)}",
        )
    if lost:
        say(
            f"  nobody looked at what {len(lost)} cite{titles_in_brackets(lost)}:",
            "only searches in new words find that",
        )
    if unanswered:
        say(
            f"arXiv did not answer for {len(unanswered)} paper(s) without S2",
            f"references: {'; '.join(map(_label, unanswered))}",
        )
        again = ("--direction", "backward", "--from", *(p.id for p in unanswered))
        say(next_step("asks arXiv again", "trace", survey.dir, *again))
    elif not closed.is_news:
        say("Tracing a paper again reads the same answers.")


def _links(source: Paper, way: Direction) -> Links:
    if way == "backward":
        return Links(source.id, "references", source.references)
    return Links(source.id, "citations", source.cites)


def _label(p: Paper) -> str:
    return (p.title or p.id)[:50]


def trace(
    survey: Survey,
    world: World,
    direction: Literal["backward", "forward", "both"],
    named: Sequence[str],
    limit: int,
    max_cite: int,
) -> int:
    """Trace the papers `named`, or when none are those of grade TO_TRACE and up that
    were not traced yet. A paper that is named is traced even if it was before, or is a
    hub: cited by more than `max_cite`. At most `limit` papers are entered per source
    and direction. When S2 stops answering its S2Error goes to the caller, and the same
    call then goes on with the round."""
    by_default = sorted(survey.graded(TO_TRACE), key=lambda p: p.id)
    sources = survey.find_all(named) or by_default
    if not sources:
        first = next_step("says what comes before that", "status", survey.dir)
        msg = f"nothing to trace: no paper of grade {TO_TRACE} and up yet\n{first}"
        raise SurveyError(msg)

    ways: list[Direction] = [w for w in DIRECTIONS if direction in (w, "both")]
    # Hub guard: never expand FROM generic canon, whose huge citer pool is off-topic
    # and pollutes the graph. Hubs still count in the ranking, for little. (Inciteful
    # degree-cap idiom.)
    hubs = [p.id for p in sources if p.cites > max_cite and not named]
    survey.skip_hubs(hubs)
    done = survey.open_round.traced  # by a run that was cut short
    # What this round already finished is done; what an earlier round traced is skipped
    # unless it is named.
    todo: dict[str, list[Direction]] = {
        source.id: [
            way
            for way in ways
            if source.id not in hubs
            and (source.id, way) not in done
            and (named or way not in source.traced)
        ]
        for source in sources
    }
    client = S2(world, survey.files.cache)
    answers = client.links(
        [_links(source, way) for source in sources for way in todo[source.id]], limit
    )
    came: dict[Links, list[S2Paper]] = {}
    # What came at once is entered at once, before anything is waited for.
    to_enter: list[Answer] = []
    without: list[Paper] = []  # those that S2 has no references for

    def enter() -> None:
        if to_enter:
            survey.add_traces(to_enter, picked=bool(named))
            to_enter.clear()

    def trace_source(source: Paper) -> None:
        nonlocal came
        for way in todo[source.id]:
            links = _links(source, way)
            if links not in came:
                enter()
                came = dict(next(answers))
            found = came.pop(links)
            if found or way == "forward":
                to_enter.append(Answer(source.id, way, found))
            else:
                without.append(source)

    warn(f"tracing {direction} from {len(sources)} paper(s)")
    try:
        for i, source in enumerate(sources, 1):
            if source.id in hubs:
                warn(
                    f"  [{i}/{len(sources)}] skipped, as {source.cites} papers cite",
                    f"it: {_label(source)}",
                    f" (name it to trace it: {survey.short_id(source)})",
                )
                continue
            if not todo[source.id]:
                continue
            title = (source.title or source.id)[:60]
            warn(f"  [{i}/{len(sources)}] {title}  ({'+'.join(todo[source.id])})")
            trace_source(source)
        enter()
        for answer in bibliographies(without, survey, world, client):
            survey.add_traces([answer], picked=bool(named))
    except S2Error:
        so_far = survey.open_round
        say(
            f"round {so_far.number} is unfinished: {len(so_far.sources)} paper(s)",
            "traced so far",
        )
        raise

    counted = survey.open_round.sources
    # Those of an earlier round, of which nothing new came.
    skipped = sum(p.id not in hubs and p.id not in counted for p in sources)
    closed = survey.close_round(skipped=skipped, hubs=len(hubs))
    if closed.is_news:
        say(
            f"round {closed.number}: {len(closed.sources)} paper(s) traced, {skipped}",
            f"already traced, {len(hubs)} hub(s) skipped (>{max_cite} cites)",
        )
        say(
            f"  {closed.found} citing or cited papers seen, {closed.new} of them new;",
            f"{closed.new_citations} new citations",
        )
    else:
        say(
            f"nothing new: {skipped} paper(s) traced before,",
            f"{len(hubs)} hub(s) skipped (>{max_cite} cites). No round recorded.",
        )
    _say_lists(survey, closed)
    say_search(survey)
    return 0
