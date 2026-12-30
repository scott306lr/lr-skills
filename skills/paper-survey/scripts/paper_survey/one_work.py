"""Which records are one work.

S2 often has several records of a work: a preprint and the article, or one paper under
two ids. A survey holds each work once, as one node, or it would be judged twice and
its citations would count for two. So every paper comes in through `Nodes.enter`, which
folds the duplicates that it can prove. `duplicates` finds those in folders from before
some proof was known, and `look_alikes` those that only a person can tell.

To fold changes papers and citations, as one change. All else that names a paper, as the
rounds and the lists do, goes on with the id that it has, which leads to the node that
the paper is a part of now. What this node then says is for `papers.join`.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.dates import years_in
from paper_survey.papers import (
    LISTED,
    UNTRIAGED,
    Origin,
    as_paper,
    from_s2,
    join,
    note_dated,
    refresh,
)
from paper_survey.titles import TELLING_TITLE, normal_title

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from paper_survey.folder import Contents, Survey
    from paper_survey.papers import Paper, Record
    from paper_survey.s2 import S2Paper


@dataclass(frozen=True)
class Duplicates:
    """Papers that look like one work, the one to fold the others into first."""

    reason: str
    papers: tuple[Paper, ...]


class _Meta(TypedDict, total=False):
    apart: list[list[str]]  # ids of papers that look like one work and are not


def _identity(p: Paper) -> list[str]:
    """Keys that mark two S2 records as the same work (S2 sometimes issues several
    paperIds for one arXiv paper, or for a paper and its renamed revision). One title is
    one work when the first author is the same too, as an article may follow the talk
    after years, or when the year is and any author. A record that names no author is
    then one work only with another such, or it would tie together two works that share
    a title."""
    keys: list[str] = []
    if p.arxiv:
        keys.append("arxiv:" + p.arxiv.lower())
    if p.doi:
        keys.append("doi:" + p.doi.lower())
    title = normal_title(p.title)
    if len(title) >= TELLING_TITLE:
        keys += [
            f"title:{title}:{year}:{name}"
            for year in years_in(p.dates) or (None,)
            for name in _surnames(p) or ("",)
        ]
        if author := _first_author(p):
            keys.append(f"title:{title}:{author}")
    return keys


def _first_author(p: Paper) -> str:
    """Their surname, "" when nobody knows."""
    return next(iter(_surnames(p)), "")


def _surnames(p: Paper) -> list[str]:
    """What to know its authors by, as S2 may have the first names or their initials."""
    return [normal_title((name.split() or [""])[-1]) for name in p.authors]


def _own_name(p: Paper) -> tuple[str, str] | None:
    """What a paper calls its work, before the colon of the title, and its first
    author. Both outlive a new title. None when it lacks one."""
    name, colon, _ = p.title.partition(":")
    own = normal_title(name), _first_author(p)
    return own if colon and all(own) else None


def _are_near(some: Iterable[int], others: Collection[int]) -> bool:
    """Whether a year of the one work is that of the other, or next to it."""
    return any(abs(year - other) <= 1 for year in some for other in others)


def _worth(p: Paper) -> tuple[bool, bool, int]:
    """Which record of a work to go by, the highest: `trace` asks S2 for the citations
    of that one alone, and the page shows its authors and links to it. A copy in a
    journal often lacks the reference list. The grade and the reading are not of the
    record, but of the work, which keeps them."""
    return p.references > 0, bool(p.arxiv), p.cites


def _is_better(r: Record, other: Record) -> bool:
    return _worth(as_paper(r)) > _worth(as_paper(other))


def _best_first(papers: Iterable[Paper]) -> tuple[Paper, ...]:
    """The records of one work, the one to go by first."""
    return tuple(sorted(papers, key=_worth, reverse=True))


# -- papers that come in -------------------------------------------------------------
class Nodes:
    """The nodes in these contents, each by all that tells which work it is. This takes
    a look at every paper, so use one for the whole of a change."""

    def __init__(self, c: Contents, today: str) -> None:
        self._contents: Contents = c
        self._today: str = today
        # The node of each mark of a work (see `_identity`), made when first needed.
        self._known: dict[str, str] | None = None

    @property
    def _holder(self) -> dict[str, str]:
        if self._known is None:
            self._known = {}
            for pid, r in self._contents.papers.items():
                for key in _identity(as_paper(r)):
                    _ = self._known.setdefault(key, pid)
        return self._known

    def node_of(self, found: S2Paper) -> str | None:
        """The node of the work that this is a record of, or None if it is not here."""
        p = as_paper(from_s2(found))
        same = (node for key in _identity(p) if (node := self._holder.get(key)))
        return self._contents.owner.get(p.id) or next(same, None)

    def enter(
        self, found: Iterable[S2Paper], role: str, via: str, number: int = 0
    ) -> tuple[list[str], int]:
        """Add papers, or refresh the S2 part of those already here. Of two records of a
        work the better becomes the node, whichever came first, and the other an alias
        of it. A new node says how it got here: in which `role`, by what (`via`, as in
        `Paper.found_via`), and in the trace round of this `number`. Returns the node of
        each record, and how many are new."""
        c = self._contents
        origin: Origin = {
            "role": role,
            "discovered_via": via,
            "round": number,
            "after_round": c.rounds_made,
            "after_search": c.searches_made,
            "added": self._today,
        }
        nodes: list[str] = []
        new = 0
        for p in found:
            fresh, pid = from_s2(p), p["paperId"]
            node, is_known = self.node_of(p), pid in c.owner
            if node and (is_known or not _is_better(fresh, c.papers[node])):
                refresh(c.papers[node], pid, fresh)
            else:
                row = {**fresh, **UNTRIAGED, **origin}
                c.add(cast("Record", cast("object", row)))
                if node:
                    self.fold(pid, [node])
                else:
                    new += 1
                node = pid
            r = c.papers[node]
            if not is_known and pid != node:
                c.add_alias(r, pid)
            if "publicationDate" in fresh:
                note_dated(r, pid)
            elif not is_known:  # an answer from before S2 was asked for it
                r["undated"] = [*(r.get("undated") or []), pid]
            for key in _identity(as_paper(fresh)):
                _ = self._holder.setdefault(key, node)
            nodes.append(node)
        # One may have been folded into another meanwhile.
        return [c.owner[node] for node in nodes], new

    def fold(self, keep: str, drops: Collection[str]) -> None:
        """Make the nodes `drops` a part of the node `keep`, as `papers.join` has it."""
        c = self._contents
        join(c.papers[keep], [c.papers[pid] for pid in drops], c.frames.holds)
        self.remove(drops, into=keep)

    def remove(self, nodes: Collection[str], into: str = "") -> None:
        """Take these nodes out, as `Contents.remove` does."""
        self._contents.remove(nodes, into)
        self._known = None


def undated(survey: Survey) -> list[str]:
    """The ids of the records that S2 was not asked the date of, as an older version
    entered them. Those folded into a paper are among them."""
    nodes = survey.contents.papers.values()
    return [pid for r in nodes for pid in r.get("undated") or []]


def add_dates(survey: Survey, dates: Mapping[str, str | None]) -> None:
    """Enter what S2 says of the date of these records, None for nothing."""
    with survey.change() as c:
        for pid, date in dates.items():
            if node := c.owner.get(pid):
                refresh(c.papers[node], pid, {"publicationDate": date})
                note_dated(c.papers[node], pid)


def merge(survey: Survey, keep: str, drops: Iterable[str]) -> None:
    """Fold papers into `keep`, by id. It takes over their ids and citations, and
    `papers.join` says what else. Notes of the dropped papers are left alone."""
    with survey.change() as c:
        into = c.record(keep)["paperId"]
        gone = dict.fromkeys(c.record(pid)["paperId"] for pid in drops)
        _ = gone.pop(into, None)
        Nodes(c, survey.today).fold(into, gone)


# -- duplicates ----------------------------------------------------------------------
def duplicates(survey: Survey) -> list[Duplicates]:
    """The works that the survey holds as several papers, which share an arXiv id, a
    DOI, or a title and its first author, or its year and any author: each two, or
    each with a third. The reason is what the first of them share. Papers that are
    known to be apart share nothing."""
    holders: dict[str, dict[Paper, None]] = {}
    for p in survey.papers.values():
        for key in _identity(p):
            holders.setdefault(key, {})[p] = None
    apart = _apart(survey)
    works: list[tuple[str, dict[Paper, None]]] = []
    for key, same in sorted(holders.items()):
        if len(same) == 1 or any(known.issuperset(same) for known in apart):
            continue
        tied = [work for work in works if not same.keys().isdisjoint(work[1])]
        works = [work for work in works if work not in tied]
        reason = tied[0][0] if tied else key
        works.append((reason, {p: None for _, ps in tied for p in ps} | same))
    return [Duplicates(reason, _best_first(same)) for reason, same in works]


def look_alikes(survey: Survey, threshold: float) -> list[Duplicates]:
    """Papers that may be one work, to check by hand, without those that
    `duplicates` is certain of and those known to be apart: first the groups with
    one name before the colon of the title and one first author, as a retitled
    preprint has. Then pairs with one title, and those whose titles are at least
    `threshold` similar (0-1) and that have a year each that is equal or adjacent,
    the most similar first. Then pairs where all of one title is in the other, as
    when S2 took the name of the journal into it or lost the subtitle, unless they
    have first authors who differ: a title is often in that of another work.

    A group of which every paper is out of the survey is not worth a check, and late
    in a survey these are nearly all. But two that the survey cites may be one hub,
    with the citations of each too few to be listed as one."""
    ties = survey.connections()
    in_cites = sorted((tie.citing for tie in ties.values()), reverse=True)
    a_hub_has = in_cites[LISTED - 1] if len(in_cites) >= LISTED else 0
    out_of_it = {p.id for p in (*survey.left_out, *survey.outside)}
    groups = {frozenset(same.papers) for same in duplicates(survey)}
    groups.update(_apart(survey))
    out: list[Duplicates] = []

    def needs_a_check(papers: Collection[Paper]) -> bool:
        if not all(p.id in out_of_it for p in papers):
            return True
        cited = [n for p in papers if (n := ties[p.id].citing)]
        return len(cited) > 1 and sum(cited) >= a_hub_has

    def add(reason: str, papers: Collection[Paper]) -> None:
        if (
            len(papers) > 1
            and needs_a_check(papers)
            and not any(group.issuperset(papers) for group in groups)
        ):
            groups.add(frozenset(papers))
            out.append(Duplicates(reason, _best_first(papers)))

    named: dict[tuple[str, str], list[Paper]] = {}
    for p in survey.papers.values():
        if own := _own_name(p):
            named.setdefault(own, []).append(p)
    for same in named.values():
        add("one name and first author", same)
    titles = {
        pid: title
        for pid, p in survey.papers.items()
        if len(title := normal_title(p.title)) >= TELLING_TITLE
    }
    words: dict[str, set[str]] = {
        pid: set(re.findall(r"[^\W_]+", survey.papers[pid].title.lower()))
        for pid in titles
    }
    having: dict[str, list[str]] = {}
    for pid in titles:
        for word in words[pid]:
            having.setdefault(word, []).append(pid)
    years = {pid: years_in(survey.papers[pid].dates) for pid in titles}
    authors = {pid: _first_author(survey.papers[pid]) for pid in titles}
    alike: list[tuple[float, str, str]] = []
    inside: list[tuple[str, str]] = []
    for a, title_a in titles.items():
        # Only pairs that share one of a title's three rarest words are compared,
        # so a 4,750-paper survey takes thousands of comparisons, not millions.
        rare = sorted(words[a], key=lambda w: (len(having[w]), w))[:3]
        matcher = difflib.SequenceMatcher(None, "", title_a)
        for b in sorted({b for word in rare for b in having[word] if b != a}):
            title_b = titles[b]
            if title_a in title_b and (
                authors[a] == authors[b] or not (authors[a] and authors[b])
            ):
                inside.append((a, b))
            if b < a or (
                title_a != title_b
                and years[a]
                and years[b]
                and not _are_near(years[a], years[b])
            ):
                continue
            matcher.set_seq1(title_b)
            if (
                matcher.real_quick_ratio() >= threshold
                and matcher.quick_ratio() >= threshold
                and matcher.ratio() >= threshold
            ):
                alike.append((matcher.ratio(), a, b))
    for ratio, a, b in sorted(alike, key=lambda pair: -pair[0]):
        pair = survey.papers[a], survey.papers[b]
        ours, theirs = map(_surnames, pair)
        is_other = ours and theirs and set(ours).isdisjoint(theirs)
        others = ", but no author in common" if is_other else ""
        add(f"titles {ratio:.3f} alike{others}", pair)
    for a, b in inside:
        add("one title is in the other", (survey.papers[a], survey.papers[b]))
    return out


def _apart(survey: Survey) -> list[frozenset[Paper]]:
    meta = cast("_Meta", cast("object", survey.contents.meta))
    return [
        frozenset(p for pid in ids if (p := survey.get(pid)))
        for ids in meta.get("apart") or []
    ]


def keep_apart(survey: Survey, papers: Iterable[Paper]) -> None:
    """Note that these are works of their own, however alike. With a record that
    comes later they may be a group again."""
    with survey.change() as c:
        meta = cast("_Meta", cast("object", c.meta))
        meta.setdefault("apart", []).append([p.id for p in papers])
