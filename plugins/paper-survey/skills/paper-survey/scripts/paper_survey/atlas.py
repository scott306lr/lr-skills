"""The atlas: an interactive map of the survey, as one page of HTML.

The page is put together from assets/atlas/, and its JS modules share one scope, in the
order of MODULES. To add a tab, write a module that calls addTab() (see core.js), add it
to MODULES, and feed it from _page(). The page is self-contained but for Google Fonts,
so that the Artifact tool of Claude Code can publish it as it is.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Sized
from typing import TYPE_CHECKING, Literal, cast

from paper_survey import atlas_config
from paper_survey.authors import Groups, find_groups
from paper_survey.dates import DATE, in_years, padded
from paper_survey.folder import Survey, SurveyError
from paper_survey.frame import Config, Thread
from paper_survey.notes import survey_fields
from paper_survey.papers import GRADES, IN_SURVEY, TO_TRACE
from paper_survey.ranking import ORDERS
from paper_survey.s2 import FEW_TRIES, S2
from paper_survey.seed import complete_dates
from paper_survey.works import NO_THREAD, Work, mapped_works
from paper_survey.world import SKILL, World, next_step, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from paper_survey.atlas_config import (
        AtlasConfig,
        Badge,
        Card,
        Cards,
        Filter,
        Ring,
        Shape,
    )

ASSETS = SKILL / "assets" / "atlas"
STYLES = ["base.css", "groups.css"]
MODULES = [
    "text.js",
    "layout.js",
    "filter.js",
    "ties.js",
    "core.js",
    "timeline.js",
    "detail.js",
    "board.js",
    "cards.js",
    "groups.js",
    "boot.js",
]
STANDARD_VIEWS = [
    ("sota", "State of the art", "write a table under that heading in SUMMARY.md"),
    ("directions", "New directions", "number them under that heading in SUMMARY.md"),
    (
        "progression",
        "How the state of the art moved",
        "write cards.progression in atlas.json, per thread",
    ),
    (
        "insights",
        "Insights",
        "write cards.insights in atlas.json, from the findings in SUMMARY.md",
    ),
    ("open", "Open questions", "number them under that heading in SUMMARY.md"),
    ("methods", "Methods & benchmarks", "write cards.methods in atlas.json"),
    (
        "table",
        "Your ideas vs. evidence (any table)",
        "write cards.table in atlas.json",
    ),
    (
        "groups",
        "Research groups",
        "none found; they form around an author of two papers that were found",
    ),
]
_Listed = Literal["sota", "directions", "open", "possibilities"]
SUMMARY_SECTIONS: Mapping[_Listed, str] = {
    # Only at the start, as an open question may be about the state of the art.
    "sota": r"^[\d.\s]*(the )?state[ -]of[ -]the[ -]art",
    "directions": r"new directions",
    "open": r"open questions",
    # Nobody is told to write this section, but summaries on disk have it.
    "possibilities": r"possibilit",
}
THREAD_COLOURS = 10  # --c0..--c9 in assets/atlas/base.css
_NAMES_IN_WARNING = 8
_STOPWORDS = {"a", "an", "the", "of", "for", "on", "in", "and", "to", "with", "via"}
_LABEL_CHARS = 24
_FEWEST_LABEL_CHARS = 12
_AUTHORS_CITED = 2


def _cited(authors: Sequence[str]) -> str:
    stripped = [re.sub(r"(^|\s+)et al\.?$", "", name) for name in authors]
    surnames = [name.split()[-1] for name in stripped if name]
    had_et_al = stripped != list(authors)
    if surnames and (len(surnames) > _AUTHORS_CITED or had_et_al):
        return f"{surnames[0]} et al."
    return " & ".join(surnames)


def short_label(title: str, authors: Sequence[str]) -> str:
    head, colon, _ = title.partition(":")
    if colon and len(head.strip()) <= _LABEL_CHARS:
        return head.strip()
    if len(title) <= _LABEL_CHARS:
        return title
    if cited := _cited(authors):
        return cited
    out: list[str] = []
    for m in re.finditer(r"[\w'.+-]+", title):
        if len(" ".join([*out, m.group()])) > _LABEL_CHARS - 2:
            break
        out.append(m.group())
    while out and out[-1].lower() in _STOPWORDS:
        _ = out.pop()
    words = " ".join(out)
    if len(words) < _FEWEST_LABEL_CHARS:
        return title[: _LABEL_CHARS - 1].rstrip() + "…"
    return words


def _frontmatter(work: Work) -> Mapping[str, str]:
    return work.note.frontmatter if work.note else {}


def _date(work: Work) -> str:
    written = DATE.match(_frontmatter(work).get("date", ""))
    return (work.paper.date if work.paper else "") or (written[0] if written else "")


def _work(
    work: Work,
    date: str,
    cfg: AtlasConfig,
    config: Config,
) -> dict[str, object]:
    note, paper, stated = work.note, work.paper, _frontmatter(work)
    title = (paper.title if paper else "") or stated.get("title") or work.key
    listed = (paper.authors if paper else ()) or (note.authors if note else ())
    names = [name.strip() for name in listed if name.strip()]
    detail = {n: note.answer(n)[:600] for n in _detail(cfg, config)} if note else {}
    abstract = " ".join(paper.abstract.split()) if paper else ""
    return {
        "key": work.key,
        "thread": work.thread,
        "title": title,
        "short": cfg.get("shorts", {}).get(work.key)
        or stated.get("short")
        or short_label(title, names),
        "date": date,
        "t": in_years(date) if date else None,
        "authors": names,
        "venue": (paper.venue if paper else "") or stated.get("venue", ""),
        "cites": paper.cites if paper else 0,
        "arxiv": paper.arxiv if paper else "",
        "url": paper.url if paper else "",
        "grade": work.grade,
        "rank": dict(work.rank),
        "noted": note is not None,
        "read": work.is_read,
        "counter": note is not None and note.is_counter,
        "background": work.thread in cfg.get("background_threads", []),
        "role": cfg.get("roles", {}).get(work.key, ""),
        "abstract": abstract,
        "tldr": paper.tldr if paper and not abstract else "",
        "facets": {name: stated[name] for name in config.facets if name in stated},
        "fields": {name: answer for name, answer in detail.items() if answer},
    }


def _detail(cfg: AtlasConfig, config: Config) -> list[str]:
    standard = ["Problem", *survey_fields(config), "Claim", "Limitations"]
    return cfg.get("detail") or standard


def _some(names: Sequence[str]) -> str:
    more = " …" if len(names) > _NAMES_IN_WARNING else ""
    return ", ".join(names[:_NAMES_IN_WARNING]) + more


def _on_page(
    survey: Survey, works: Iterable[Work], cfg: AtlasConfig
) -> tuple[dict[str, dict[str, object]], list[str]]:
    shown: dict[str, dict[str, object]] = {}
    warnings: list[str] = []
    undated: list[str] = []
    blank: list[str] = []
    for work in works:
        if not work.paper:
            unknown = f"@{work.key}: no paper of the survey has its s2id"
            warnings.append(f"{unknown}; taken as it is")
        date = padded(cfg.get("dates", {}).get(work.key) or _date(work))
        shown[work.key] = entry = _work(work, date, cfg, survey.config)
        name = f"@{work.key}"
        if work.paper and not work.note:
            name = f"{survey.short_id(work.paper)} {work.paper.title!r}"
        if not date:
            undated.append(name)
        if work.note and work.is_read and not entry["fields"] and not entry["role"]:
            blank.append(name)
    if undated:
        where = "in the ranked list only, not on the timeline"
        give = "dates in atlas.json gives them one"
        warnings.append(
            f"{len(undated)} work(s) have no date, so {where}: {_some(undated)}; {give}"
        )
    threads = {work["thread"] for work in shown.values()} - {NO_THREAD}
    if len(threads) > THREAD_COLOURS:
        note_on_colours = (
            f"{len(threads)} threads but {THREAD_COLOURS} thread colours: lanes past "
            f"the {THREAD_COLOURS}th reuse colours; merge threads, or tell them apart "
            "by name"
        )
        warnings.append(note_on_colours)
    if blank:
        warnings.append(
            f"{len(blank)} mapped work(s) have no detail fields: {_some(blank)}"
        )
    return shown, warnings


def _grade_cuts(grades: Collection[int]) -> tuple[list[dict[str, object]], int]:
    lowest = min(grades, default=IN_SURVEY)
    everything = f"All ({IN_SURVEY}+)" if lowest >= IN_SURVEY else "All"
    cuts: list[dict[str, object]] = [
        {"name": f"Core ({max(GRADES)})", "from": max(GRADES)},
        {"name": f"Key ({TO_TRACE}+)", "from": TO_TRACE},
        {"name": everything, "from": 0},
    ]
    opens_at = TO_TRACE if max(grades, default=0) >= TO_TRACE else 0
    return cuts, opens_at


def _page(
    survey: Survey,
    cfg: AtlasConfig,
    found: Collection[Work],
    works: dict[str, dict[str, object]],
    groups: Groups,
    today_in_years: float,
) -> tuple[dict[str, object], list[str]]:
    config = survey.config
    key_of = {work.paper.id: work.key for work in found if work.paper}
    lanes = {work.thread for work in found}
    cards, unused = _with_summary(cfg.get("cards", {}), survey, works)
    tables = _summary_tables(survey)
    for section, rows in tables.items():
        unused += _no_note(_keys_in("\n".join(rows)), f"in a {section} table", works)
    steps = {t: s for t, s in cards.get("progression", {}).items() if s}
    unused += [
        f"cards.progression.{thread} is not shown: no work on the map is of that thread"
        for thread in steps
        if thread not in lanes
    ]
    cards["progression"] = {t: s for t, s in steps.items() if t in lanes}
    cuts, cut = _grade_cuts([work.grade for work in found])

    shape, ring, badge = cfg.get("shape"), cfg.get("ring"), cfg.get("badge")
    data: dict[str, object] = {
        "id": re.sub(r"[^a-z0-9]+", "-", survey.dir.resolve().name.lower()).strip("-"),
        "title": cfg.get("title") or "Survey atlas",
        "eyebrow": cfg.get("eyebrow") or config.question[:160],
        "lede": cfg.get("lede", ""),
        "footer": cfg.get("footer", ""),
        "initial": cfg.get("initial") or next(iter(works), None),
        "today": today_in_years,
        "threads": [
            {"id": tid, "name": t.name, "sub": t.sub}
            for tid, t in [*config.threads.items(), (NO_THREAD, Thread("No thread"))]
            if tid in lanes
        ],
        "shape": shape,
        "ring": {"solid": [], "dashed": [], **ring} if ring else None,
        "badge": badge,
        "filters": _filters([shape, ring, badge, *cfg.get("filters", [])], config),
        "detail": _detail(cfg, config),
        "cards": {name: section for name, section in cards.items() if section},
        "tables": tables,
        "web": _web(survey),
        "cuts": cuts,
        "cut": cut,
        "orders": [
            {"id": order, "name": what.capitalize()} for order, what in ORDERS.items()
        ],
        "papers": [
            {**work, "people": groups["team"].get(key, [])}
            for key, work in works.items()
        ],
        "edges": sorted(
            (key_of[citing], key_of[cited])
            for citing, cited in survey.citations
            if citing in key_of and cited in key_of
        ),
        "groups": groups["groups"],
        "people": groups["people"],
    }
    return data, unused


def _filters(
    styles: Iterable[Shape | Ring | Badge | Filter | None], config: Config
) -> list[dict[str, object]]:
    filters: dict[str, dict[str, object]] = {}
    for style in filter(None, styles):
        facet = style["facet"]
        values = list(config.facets[facet].values)
        one = filters.setdefault(facet, {"facet": facet, "values": values})
        if "label" in style:
            _ = one.setdefault("label", style["label"])
    return list(filters.values())


def missing_views(data: Mapping[str, object]) -> list[str]:
    filled = {
        **cast("dict[str, object]", data["tables"]),
        **cast("dict[str, object]", data["cards"]),
        "groups": data["groups"],
    }
    return [
        f"{title}: {how}" for name, title, how in STANDARD_VIEWS if not filled.get(name)
    ]


def _as_card(item: str) -> Card:
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)$", item) or re.match(
        r"(.+?[.:?])\s+(.*)$", item
    )
    title, body = m.groups() if m else (item, "")
    end = ". " if item.startswith("**") else ".: "
    return {
        "title": str(title).rstrip(end),
        "body": str(body),
        "refs": _keys_in(item),
    }


def _keys_in(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"@([a-z][\w-]*\d{4}[\w-]*)", text)))


def _no_note(cited: Iterable[str], where: str, keys: Collection[str]) -> list[str]:
    return [
        f"SUMMARY.md cites @{key} {where}, and the map has no note of that name"
        for key in cited
        if key not in keys
    ]


def _numbered(text: str) -> list[str]:
    items: list[str] = []
    inside = False
    for line in text.splitlines():
        m = re.match(r"\d+\.\s+(.*)$", line)
        if m:
            items.append(m.group(1))
            inside = True
        elif not line.strip():
            inside = False
        elif inside and line[0].isspace():
            items[-1] += " " + line.strip()
    return items


def _sections(survey: Survey) -> Iterator[tuple[_Listed, str]]:
    path = survey.files.summary
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    for part in re.split(r"^## +", text, flags=re.MULTILINE)[1:]:
        heading, _, body = part.partition("\n")
        for section, pattern in SUMMARY_SECTIONS.items():
            if re.search(pattern, heading, re.IGNORECASE):
                yield section, body
                break


def _summary_lists(survey: Survey) -> dict[_Listed, list[Card]]:
    out: dict[_Listed, list[Card]] = {}
    for section, body in _sections(survey):
        if cards := [_as_card(item) for item in _numbered(body)]:
            _ = out.setdefault(section, cards)
    return out


def _summary_tables(survey: Survey) -> dict[_Listed, list[str]]:
    out: dict[_Listed, list[str]] = {}
    for section, body in _sections(survey):
        lines = [line.strip() for line in body.splitlines()]
        if any(line.startswith("|") for line in lines):
            rows = [line for line in lines if not line or line.startswith("|")]
            _ = out.setdefault(section, rows)
    return out


def _with_summary(
    cards: Cards, survey: Survey, keys: Collection[str]
) -> tuple[Cards, list[str]]:
    full: Cards = {**cards}
    unused: list[str] = []
    for section, items in _summary_lists(survey).items():
        written: list[Card] = cards.get(section) or []
        if written:
            # Refs may differ: a list has only those in its text, and people add others.
            texts = [
                [(c.get("title"), c.get("body")) for c in s] for s in (written, items)
            ]
            if texts[0] != texts[1]:
                clash = (
                    f"cards.{section} in atlas.json is shown, not the list in "
                    "SUMMARY.md, which differs; delete it there to show the list"
                )
                unused.append(clash)
            continue
        for card in items:
            refs = card.get("refs") or []
            unused += _no_note(refs, f"under {card.get('title')!r}", keys)
            card["refs"] = [key for key in refs if key in keys]
        full[section] = items
    return full, unused


def _web(survey: Survey) -> list[str] | None:
    path = survey.files.web_sources
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.strip().splitlines()
    top_headings = [line for line in lines if line.startswith("# ")]
    has_title = top_headings == lines[:1]
    if has_title:
        lines = lines[1:]
    return lines or None


_DATA = ("const DATA = ", ";\n</script>")


def _page_data(page: Path) -> dict[str, object]:
    try:
        text = page.read_text(encoding="utf-8")
        data = text.split(_DATA[0], 1)[1].split(_DATA[1], 1)[0]
        return cast("dict[str, object]", json.loads(data))
    except OSError as e:
        msg = f"cannot read {page}: {e.strerror}"
        raise SurveyError(msg) from e
    except (IndexError, ValueError) as e:
        msg = f"{page} is no page that atlas built"
        raise SurveyError(msg) from e


def diff(survey: Survey, published: Path) -> int:
    if not survey.files.atlas_page.is_file():
        build_it = next_step("builds it", "atlas", survey.dir)
        msg = f"the survey has no page yet\n{build_it}"
        raise SurveyError(msg)
    before, after = _page_data(published), _page_data(survey.files.atlas_page)
    # A published page may lack a key that is here and empty, which changes nothing.
    changed = [
        name
        for name in sorted({*before, *after})
        if (before.get(name) or None) != (after.get(name) or None)
    ]
    for name in changed:
        a, b = before.get(name), after.get(name)
        if name in {"cards", "tables"}:
            sections = cast("_Sections", a or {}), cast("_Sections", b or {})
            _diff_sections(name, *sections)
        elif name == "papers":
            _diff_papers(cast("_Works", a or []), cast("_Works", b or []))
        elif isinstance(a or b, list | dict):
            say(f"{name}: changed ({_size(a)} → {_size(b)})")
        else:
            say(f"{name}: {str(a)[:60]!r} → {str(b)[:60]!r}")
    if not changed:
        say("no data changes")
    return 0


def _size(value: object) -> str:
    return str(len(value)) if isinstance(value, Sized) else repr(value)


_Sections = dict[str, "list[object] | None"]
_Works = list[dict[str, str]]


def _diff_sections(name: str, a: _Sections, b: _Sections) -> None:
    for section in sorted({*a, *b}):
        if a.get(section) != b.get(section):
            before, after = (len(items.get(section) or []) for items in (a, b))
            how = f"{before} → {after} item(s)" if name == "cards" else "changed"
            say(f"{name}.{section}: {how}")


def _diff_papers(a: _Works, b: _Works) -> None:
    old, new = ({work["key"]: work for work in works} for works in (a, b))
    changed = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    say(
        f"papers: +{len(new.keys() - old.keys())} \u2212{len(old.keys() - new.keys())}",
        f"~{len(changed)}" + (f" (e.g. {', '.join(changed[:5])})" if changed else ""),
    )


def render(data: Mapping[str, object]) -> str:
    def joined(names: Iterable[str]) -> str:
        return "".join((ASSETS / name).read_text(encoding="utf-8") for name in names)

    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # To HTML '</script>' in a text ends the block, and '<!--<script>' keeps it open.
    js = js.replace("<", "\\u003c")
    return (
        joined(["page.html"])
        .replace("/*ATLAS_CSS*/\n", joined(STYLES))
        .replace("/*ATLAS_JS*/\n", joined(MODULES))
        .replace("{{TITLE}}", html.escape(str(data["title"])))
        .replace("/*ATLAS_DATA*/", _DATA[0] + js + ";")
    )


def atlas(survey: Survey, world: World) -> int:
    cfg = atlas_config.read(survey, mapped_works(survey))
    complete_dates(survey, world)
    found = mapped_works(survey)
    works, warnings = _on_page(survey, found, cfg)
    client = S2(world, survey.files.cache, FEW_TRIES)
    groups, trouble = find_groups(survey, found, client)
    today_in_years = in_years(world.today())
    data, unused = _page(survey, cfg, found, works, groups, today_in_years)
    warnings += unused
    if trouble:
        missed = f"the research groups lack what S2 did not answer ({trouble})"
        warnings.append(f"{missed}; build again later for the rest")
    for warning in warnings:
        warn(f"warning: {warning}")
    page = render(data)
    save_text(survey.files.atlas_page, page)
    size = {
        name: len(cast("list[object]", data[name]))
        for name in ("papers", "threads", "edges", "groups")
    }
    say(
        f"wrote {survey.files.atlas_page}: {size['papers']} works in",
        f"{size['threads']} lanes, {size['edges']} citation links,",
        f"{size['groups']} research groups, {len(page.encode()) // 1024} KB;",
        f"{sum(work.is_read for work in found)} works were read in depth",
    )
    loose = sum(work.thread == NO_THREAD for work in found)
    if loose:
        say(f"{loose} work(s) are on no thread, so in a lane of their own")
        if survey.config.threads:
            say(next_step("takes 'ID - THREAD' lines", "triage", survey.dir))
        else:
            define = "init", survey.dir, "--thread", "ID:NAME"
            say(next_step("defines a thread", *define))
    gaps = missing_views(data)
    if gaps:
        say("\n".join(["standard views missing:", *(f"  - {gap}" for gap in gaps)]))
        say(atlas_config.SEE_FORMAT)
    else:
        say("standard views: all present")
    return 0
