"""Trace the citations of papers: backward to those that they cite, and forward to those
that cite them.

A source counts as traced also when a service that may have its reference list did not
answer, so that the survey can converge on a machine that a service never answers. Each
later run asks for such a list again."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from paper_survey import rounds
from paper_survey.folder import SurveyError
from paper_survey.papers import BESIDE_S2, DIRECTIONS, TO_TRACE
from paper_survey.references import bibliographies
from paper_survey.rounds import Answer
from paper_survey.s2 import S2, Links, S2Error
from paper_survey.status import say_search, titles_in_brackets, who_had
from paper_survey.world import next_step, say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paper_survey.folder import Survey
    from paper_survey.papers import Direction, ListState, Paper
    from paper_survey.rounds import OpenRound
    from paper_survey.s2 import S2Paper
    from paper_survey.world import World


MAX_CITE = 5000


def _say_lists(survey: Survey, closed: OpenRound, max_cite: int) -> None:
    def those(state: ListState) -> list[Paper]:
        return [p for p in closed.backward if p.reference_list == state]

    lost, unanswered = those("none"), those("unanswered")
    beside = [p for p in closed.backward if p.reference_list in BESIDE_S2]
    if without := len(beside) + len(lost) + len(unanswered):
        say(
            f"  S2 has no reference list for {without} of the traced papers, as many",
            f"publishers withhold theirs: {who_had(beside)}",
        )
    if left_out := sum(p.left_out for p in beside):
        say(
            f"  {left_out} references in these lists were left out, as they have no id",
            "to look them up by, or S2 has no such paper",
        )
    if lost:
        say(
            f"  nobody looked at what {len(lost)} cite{titles_in_brackets(lost)}:",
            "only searches in new words find that",
        )
    if unanswered:
        say(
            f"{' or '.join(BESIDE_S2)} did not answer for {len(unanswered)} paper(s)",
            f"without S2 references{titles_in_brackets(unanswered)}",
        )
        again = ["--direction", "backward"]
        if max_cite != MAX_CITE:
            again += ["--max-cite", str(max_cite)]
        if any((p.grade or 0) < TO_TRACE or p.cites > max_cite for p in unanswered):
            again += ["--from", *(p.id for p in unanswered)]
        say(next_step("asks for their lists again", "trace", survey.dir, *again))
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
    """Trace the papers `named`, or when none are, those of grade TO_TRACE and up that
    are still to be traced. A paper that is named is traced even if it was before, or is
    a hub: cited by more than `max_cite`. At most `limit` papers are entered per source
    and direction. When S2 stops answering its S2Error goes to the caller, and the same
    call then goes on with the round."""
    by_default = sorted(survey.graded(TO_TRACE), key=lambda p: p.id)
    sources = survey.find_all(named) or by_default
    if not sources:
        first = next_step("says what comes before that", "status", survey.dir)
        msg = f"nothing to trace: no paper of grade {TO_TRACE} and up yet\n{first}"
        raise SurveyError(msg)

    ways: list[Direction] = [w for w in DIRECTIONS if direction in (w, "both")]
    # Most of the many papers around a hub are off-topic.
    hubs = [p.id for p in sources if p.cites > max_cite and not named]
    rounds.skip_hubs(survey, hubs)
    others = [p for p in sources if p.id not in hubs]
    todo = rounds.to_trace(survey, others, ways, again=bool(named))
    client = S2(world, survey.files.cache)
    answers = client.links(
        [_links(source, way) for source in others for way in todo[source.id]], limit
    )
    came: dict[Links, list[S2Paper]] = {}
    to_enter: list[Answer] = []
    without_list: list[Paper] = []

    def enter() -> None:
        if to_enter:
            rounds.add_traces(survey, to_enter, picked=bool(named))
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
                without_list.append(source)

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
        for some in bibliographies(without_list, survey, world, client):
            rounds.add_traces(survey, some, picked=bool(named))
    except S2Error:
        so_far = rounds.open_round(survey)
        say(
            f"round {so_far.number} is unfinished: {len(so_far.sources)} paper(s)",
            "traced so far",
        )
        raise

    # Two of them may have become one paper.
    present = [survey.get(p.id) for p in others]
    skipped = len({p.id for p in present if p} - rounds.open_round(survey).sources)
    closed = rounds.close_round(survey, skipped=skipped, hubs=len(hubs))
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
    _say_lists(survey, closed, max_cite)
    say_search(survey)
    return 0
