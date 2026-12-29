"""Render the survey as an interactive atlas: one timeline lane per sub-thread,
citation links between the mapped works, a per-paper detail panel, and tabs
for progression / insights / open questions / possibilities / methods / a
free-form table / research groups.

  python3 atlas.py DIR                       # atlas.json → atlas.html
  python3 atlas.py DIR --out page.html --initial <notekey>
  python3 atlas.py DIR --import-summary      # SUMMARY.md lists → empty card sections
  python3 atlas.py --diff OLD.html NEW.html  # what changed between two built pages

The standard atlas has every view in STANDARD_VIEWS; the build lists the ones
missing so a survey's deliverable is complete. Research groups come from
DIR/authors.json (`authors.py DIR`).

The page is assembled from assets/atlas/: page.html (markup), *.css, and the
JS modules in MODULES order, sharing one scope. To add a view, write a module
that calls addTab() (see core.js), add it to MODULES, and feed it from build().

What lands on the map: every note whose frontmatter `thread:` names a thread
of the survey (set them with `store.py init --thread ID:NAME:SUB`, and per
paper with `store.py set-many` or the note itself). Detail fields come
from the note's `## Survey fields` and `## Interrogation` bullets.

atlas.json is optional; so is every key in it. AtlasConfig below lists them.

Every KEY in it is a note key (the filename without '@' and '.md'). Unknown keys,
threads or facet values fail the build with a list, so a renamed note cannot
silently drop a card's link. The output is a single self-contained page (the
template loads only Google Fonts) that the Artifact tool can publish as-is.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from collections.abc import Sized
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, cast

from folder import DEEP_READ, Config, Paper, Survey, SurveyError
from notes import Note, mapped_notes, survey_fields
from world import World, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from authors import Group, Groups

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "atlas"
STYLES = ["base.css", "groups.css"]
MODULES = [
    "core.js",
    "timeline.js",
    "detail.js",
    "cards.js",
    "groups.js",
    "boot.js",
]
# (cards section, tab title, how to fill it). "groups" comes from authors.py, and
# is no card.
STANDARD_VIEWS = [
    (
        "progression",
        "How the state of the art moved",
        "write cards.progression per thread",
    ),
    ("insights", "Insights", "write cards.insights from SUMMARY.md findings"),
    ("open", "Open questions", "--import-summary, or write cards.open"),
    (
        "possibilities",
        "Possibilities",
        "--import-summary, or write cards.possibilities",
    ),
    ("methods", "Methods & benchmarks", "write cards.methods"),
    ("table", "Your ideas vs. evidence (any table)", "write cards.table"),
    ("groups", "Research groups", "run `authors.py DIR`"),
]
# Headings of the summary whose numbered lists --import-summary turns into cards.
SUMMARY_SECTIONS = {"open": r"open questions", "possibilities": r"possibilit"}
SHAPES = {"circle", "diamond", "half", "square", "dot"}
THREAD_COLOURS = 10  # --c0..--c9 in assets/atlas/base.css
MID_YEAR = 6  # the month a work is drawn at when only its year is known
_STOPWORDS = {"a", "an", "the", "of", "for", "on", "in", "and", "to", "with", "via"}


# -- atlas.json ----------------------------------------------------------------
class Card(TypedDict, total=False):
    title: str
    body: str  # may use **bold** and `code`
    thread: str  # insights only
    refs: list[str]  # note keys


class TableRow(TypedDict, total=False):
    cells: list[str]
    refs: list[str]


class Table(TypedDict, total=False):
    title: str
    columns: list[str]
    rows: list[TableRow]


class Cards(TypedDict, total=False):
    progression: dict[str, list[tuple[str, str]]]  # thread -> [note key, text] steps
    insights: list[Card]
    open: list[Card]
    possibilities: list[Card]  # untested directions
    methods: list[Card]
    table: Table


class FacetStyle(TypedDict, total=False):
    """How the timeline shows a facet. `map` is for shape (value -> one of SHAPES)
    and badge (value -> short marker after the label); `solid` and `dashed` list
    the values that get such a ring."""

    facet: str
    label: str
    map: dict[str, str]
    solid: list[str]
    dashed: list[str]
    values: list[str]  # filled in by the build


class AtlasConfig(TypedDict, total=False):
    title: str
    eyebrow: str
    lede: str
    footer: str
    initial: str  # the note key selected first
    shape: FacetStyle
    ring: FacetStyle
    badge: FacetStyle
    filters: list[FacetStyle]  # extra facet filters, also shown as detail pills
    background_threads: list[str]  # lanes of context works (no "not deep-read" flag)
    # Detail-panel order; by default Problem, the survey's fields, Claim, Limitations.
    detail: list[str]
    # Per-paper overrides, by note key. Dates are "YYYY-MM".
    shorts: dict[str, str]
    roles: dict[str, str]
    dates: dict[str, str]
    cards: Cards


# -- the works on the map --------------------------------------------------------
_LABEL = 24  # characters that fit beside a mark


def short_label(title: str) -> str:
    """A title's name part ('EAGLE-3: Scaling…' → 'EAGLE-3'), else its first words."""
    head, colon, _ = title.partition(":")
    if colon and len(head.strip()) <= _LABEL:
        return head.strip()
    out: list[str] = []
    for m in re.finditer(r"[\w'.+-]+", title):
        if len(" ".join([*out, m.group()])) > _LABEL - 2:
            break
        out.append(m.group())
    while out and out[-1].lower() in _STOPWORDS:
        _ = out.pop()
    return " ".join(out) or title[: _LABEL - 2]


def _date(note: Note, paper: Paper | None, stated: str) -> tuple[int, int, bool] | None:
    """A work's year and month, and whether the month is a guess."""
    if stated:
        year, _, month = stated.partition("-")
        return int(year), int(month or MID_YEAR), False
    written = re.match(r"\d{4}", note.frontmatter.get("date", ""))
    year = (paper and paper.year) or (written and int(written.group()))
    if not year:
        return None
    arxiv = re.match(r"\d\d(0[1-9]|1[0-2])\.\d{4,5}", paper.arxiv if paper else "")
    return (year, int(arxiv.group(1)), False) if arxiv else (year, MID_YEAR, True)


def _shortened(text: str, most: int) -> str:
    text = " ".join(text.split())
    return text[:most] + "…" if len(text) > most else text


def _work(
    note: Note,
    paper: Paper | None,
    date: tuple[int, int, bool],
    cfg: AtlasConfig,
    config: Config,
) -> dict[str, object]:
    """What the page knows about one work."""
    stated = note.frontmatter
    title = (paper.title if paper else "") or stated.get("title") or note.key
    byline = stated.get("authors", "").split(",")[:1]
    names = (paper.authors if paper else ()) or byline
    reading_pass = note.reading_pass
    if paper and not stated.get("pass"):
        reading_pass = paper.reading_pass
    role = (cfg.get("roles") or {}).get(note.key, "")
    if paper and not role and reading_pass < DEEP_READ:
        role = _shortened(paper.abstract, 320)
    detail = {name: note.answer(name)[:600] for name in _detail(cfg, config)}
    year, month, approximate = date
    return {
        "key": note.key,
        "thread": note.thread,
        "title": title,
        "short": (cfg.get("shorts") or {}).get(note.key)
        or stated.get("short")
        or short_label(title),
        "year": year,
        "month": month,
        "approx": approximate,
        "authors": names[0] + (" et al." if len(names) > 1 else "")
        if names and names[0]
        else "",
        "venue": (paper.venue if paper else "") or stated.get("venue", ""),
        "cites": paper.cites if paper else 0,
        "arxiv": paper.arxiv if paper else "",
        "url": paper.url if paper else "",
        "pass": reading_pass,
        "counter": stated.get("counter", "").lower() == "true",
        "background": note.thread in (cfg.get("background_threads") or []),
        "role": role,
        "facets": {name: stated.get(name, "") for name in config.facets},
        "fields": {name: answer for name, answer in detail.items() if answer},
    }


def _detail(cfg: AtlasConfig, config: Config) -> list[str]:
    standard = ["Problem", *survey_fields(config), "Claim", "Limitations"]
    return cfg.get("detail") or standard


# -- checking atlas.json -----------------------------------------------------------
def _card_errors(cards: Cards, keys: Collection[str], config: Config) -> list[str]:
    """Threads and note keys that cards name and the map does not have."""
    refs: list[tuple[str, str]] = []  # (where, note key)
    threads: list[tuple[str, str]] = []
    for thread, steps in (cards.get("progression") or {}).items():
        threads.append(("cards.progression", thread))
        refs += [(f"cards.progression.{thread}", key) for key, _ in steps]
    sections = {
        "insights": cards.get("insights"),
        "open": cards.get("open"),
        "possibilities": cards.get("possibilities"),
    }
    for name, section in sections.items():
        for i, card in enumerate(section or []):
            where = f"cards.{name}[{i}]"
            refs += [(where, key) for key in card.get("refs") or []]
            if card.get("thread"):
                threads.append((where, card.get("thread", "")))
    for i, row in enumerate((cards.get("table") or {}).get("rows") or []):
        refs += [(f"cards.table.rows[{i}]", key) for key in row.get("refs") or []]
    return [
        *(
            f"{at}: unknown thread {t!r}"
            for at, t in threads
            if t not in config.threads
        ),
        *(f"{at}: unknown note key {key!r}" for at, key in refs if key not in keys),
    ]


def _style_errors(cfg: AtlasConfig, config: Config) -> list[str]:
    """Facets and facet values that a style names and the survey does not have."""
    styles = {
        name: style
        for name, style in (
            ("shape", cfg.get("shape")),
            ("ring", cfg.get("ring")),
            ("badge", cfg.get("badge")),
            *((f"filters[{i}]", f) for i, f in enumerate(cfg.get("filters") or [])),
        )
        if style
    }
    errors: list[str] = []
    for name, style in styles.items():
        facet = style.get("facet", "")
        if facet not in config.facets:
            has = list(config.facets)
            errors.append(f"{name}.facet {facet!r} is not a meta.json facet {has}")
            continue
        values = config.facets[facet].values
        used = {
            *(style.get("map") or {}),
            *(style.get("solid") or []),
            *(style.get("dashed") or []),
        }
        errors += [
            f"{name}: value {v!r} is not in facet {facet} {sorted(values)}"
            for v in sorted(used - set(values))
        ]
    shapes = (cfg.get("shape") or {}).get("map") or {}
    errors += [
        f"shape.map: unknown shape {shape!r} (use {sorted(SHAPES)})"
        for shape in shapes.values()
        if shape not in SHAPES
    ]
    return errors


# -- building the page's data --------------------------------------------------------
# What the page shows of a person who helps form a group. One-paper co-authors only
# need a name and a group.
_PERSON = (
    "name",
    "works",
    "papers",
    "group",
    "core",
    "affiliations",
    "hIndex",
    "paperCount",
    "url",
    "merge",
    "split",
)
_COAUTHOR = ("name", "works", "group")


class _MapGroups(TypedDict):
    team: dict[str, list[str]]
    people: dict[str, dict[str, object]]
    groups: list[Group]


def _groups(survey: Survey, keys: Collection[str]) -> _MapGroups | None:
    """The research groups trimmed to the works on this map, or None before
    authors.py has run."""
    if not survey.files.groups.is_file():
        return None
    text = survey.files.groups.read_text(encoding="utf-8")
    found = cast("Groups", json.loads(text))
    team = {key: people for key, people in found["team"].items() if key in keys}
    on_map = {person for people in team.values() for person in people}
    people = {
        person: {
            k: v
            for k in (_PERSON if record.get("core") else _COAUTHOR)
            if (v := record.get(k)) not in (None, [], "")
        }
        for person, record in found["people"].items()
        if person in on_map
    }
    for group in found["groups"]:
        group["works"] = [key for key in group["works"] if key in keys]
    return {"team": team, "people": people, "groups": found["groups"]}


def build(
    survey: Survey, cfg: AtlasConfig, initial: str | None
) -> tuple[dict[str, object], list[str], list[str]]:
    """The page's data, the errors that forbid it, and warnings."""
    config = survey.config
    if not config.threads:
        hint = "add them with `store.py init DIR --thread ID:NAME[:SUBTITLE]`"
        return {}, [f"meta.json has no threads: {hint}"], []
    errors: list[str] = []
    warnings: list[str] = []
    works: dict[str, dict[str, object]] = {}  # by note key
    key_of: dict[str, str] = {}  # paper id -> note key
    for note in mapped_notes(survey):
        paper = survey.get(note.paper_id)
        if paper:
            key_of[paper.id] = note.key
        else:
            warnings.append(
                f"@{note.key}: s2id not in papers.jsonl; using note frontmatter only"
            )
        date = _date(note, paper, (cfg.get("dates") or {}).get(note.key, ""))
        if date:
            works[note.key] = _work(note, paper, date, cfg, config)
        else:
            fix = f"add dates.{note.key} = 'YYYY-MM' to atlas.json"
            errors.append(f"@{note.key}: no year ({fix})")

    cards = cfg.get("cards") or {}
    first = initial or cfg.get("initial")
    errors += _card_errors(cards, works, config) + _style_errors(cfg, config)
    if first and first not in works:
        errors.append(f"initial: unknown note key {first!r}")
    lanes = {work["thread"] for work in works.values()}
    if len(lanes) > THREAD_COLOURS:
        note_on_colours = (
            f"{len(lanes)} threads but {THREAD_COLOURS} thread colours: lanes past the "
            f"{THREAD_COLOURS}th reuse colours; merge threads, or tell them apart by "
            "name"
        )
        warnings.append(note_on_colours)
    blank = [f"@{key}" for key, w in works.items() if not w["fields"] and not w["role"]]
    if blank:
        shown = ", ".join(blank[:8]) + (" …" if len(blank) > len(blank[:8]) else "")
        warnings.append(f"{len(blank)} mapped work(s) have no detail fields: {shown}")
    if errors:
        return {}, errors, warnings

    groups = _groups(survey, works)
    for key, work in works.items():
        work["people"] = groups["team"].get(key, []) if groups else []

    def with_values(style: FacetStyle) -> FacetStyle:
        values = config.facets[style.get("facet", "")].values
        return {**style, "values": list(values)}

    shape, ring = cfg.get("shape"), cfg.get("ring")
    now = time.localtime()
    data: dict[str, object] = {
        "id": re.sub(r"[^a-z0-9]+", "-", survey.dir.resolve().name.lower()).strip("-"),
        "title": cfg.get("title") or "Survey atlas",
        "eyebrow": cfg.get("eyebrow") or config.question[:160],
        "lede": cfg.get("lede") or "",
        "footer": cfg.get("footer") or "",
        "initial": first or next(iter(works), None),
        "today": now.tm_year + (now.tm_mon - 0.5) / 12,
        "threads": [
            {"id": tid, "name": t.name, "sub": t.sub}
            | ({"keywords": list(t.keywords)} if t.keywords else {})
            for tid, t in config.threads.items()
            if tid in lanes
        ],
        "shape": with_values(shape) if shape else None,
        "ring": {"solid": [], "dashed": [], **ring} if ring else None,
        "filters": [with_values(f) for f in cfg.get("filters") or []],
        "badge": cfg.get("badge"),
        "detail": _detail(cfg, config),
        "cards": cards,
        "papers": list(works.values()),
        "edges": sorted(
            (key_of[citing], key_of[cited])
            for citing, cited in survey.citations
            if key_of.get(citing) in works and key_of.get(cited) in works
        ),
        "groups": groups["groups"] if groups else None,
        "people": groups["people"] if groups else None,
    }
    return data, errors, warnings


def missing_views(data: Mapping[str, object]) -> list[str]:
    """STANDARD_VIEWS this build lacks, as 'title: how to fill it' lines."""
    filled = {**cast("Cards", data["cards"]), "groups": data["groups"]}
    return [
        f"{title}: {how}" for name, title, how in STANDARD_VIEWS if not filled.get(name)
    ]


# -- cards from the summary ----------------------------------------------------------
def _as_card(item: str) -> Card:
    """`**Title.** body` keeps the bold title; plain text splits at its first
    sentence. `@key` mentions become refs."""
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)$", item) or re.match(
        r"(.+?[.:?])\s+(.*)$", item
    )
    title, body = m.groups() if m else (item, "")
    end = ". " if item.startswith("**") else ".: "
    refs = [r.group(1) for r in re.finditer(r"@([a-z][\w-]*\d{4}[\w-]*)", item)]
    return {
        "title": str(title).rstrip(end),
        "body": str(body),
        "refs": list(dict.fromkeys(refs)),
    }


def _numbered(text: str) -> list[str]:
    """The items of a numbered list, each joined into one line."""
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


def summary_lists(text: str) -> dict[str, list[Card]]:
    """The numbered lists under the SUMMARY_SECTIONS headings, as cards."""
    out: dict[str, list[Card]] = {}
    for part in re.split(r"^## +", text, flags=re.MULTILINE)[1:]:
        heading, _, body = part.partition("\n")
        for section, pattern in SUMMARY_SECTIONS.items():
            if section not in out and re.search(pattern, heading, re.IGNORECASE):
                out[section] = [_as_card(item) for item in _numbered(body)]
                break
    return out


def import_summary(survey: Survey, cfg_path: Path, *, force: bool) -> int:
    if not survey.files.summary.is_file():
        warn(f"no {survey.files.summary}")
        return 1
    cfg = _read_config(cfg_path)
    cards = cast("dict[str, list[Card]]", cast("object", cfg.setdefault("cards", {})))
    summary = survey.files.summary.read_text(encoding="utf-8")
    for section, items in summary_lists(summary).items():
        written = cards.get(section) or []
        if written and not force:
            say(
                f"  kept cards.{section} ({len(written)} written already;",
                "--force replaces it)",
            )
            continue
        old = {card.get("title"): card.get("refs") or [] for card in written}
        for card in items:  # a re-import keeps refs added by hand
            card["refs"] = card.get("refs") or old.get(card.get("title")) or []
        cards[section] = items
        bare = (
            " (some without refs: add note keys;"
            " `notes.py find DIR TEXT` looks them up)"
        )
        say(
            f"  cards.{section}: {len(items)} item(s) from SUMMARY.md"
            + ("" if all(card.get("refs") for card in items) else bare)
        )
    save_text(cfg_path, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    say(f"wrote {cfg_path}; rebuild with `atlas.py {survey.dir}`")
    return 0


# -- the page --------------------------------------------------------------------
_DATA = ("const DATA = ", ";\n</script>")


def page_data(page: Path) -> dict[str, object]:
    """The data in a built atlas page (a raw build or a saved published copy)."""
    text = page.read_text(encoding="utf-8")
    data = text.split(_DATA[0], 1)[1].split(_DATA[1], 1)[0]
    return cast("dict[str, object]", json.loads(data.replace("<\\/", "</")))


def diff(old: Path, new: Path) -> int:
    """Print which parts of the data differ between two built pages."""
    before, after = page_data(old), page_data(new)
    changed = [k for k in sorted({*before, *after}) if before.get(k) != after.get(k)]
    for name in changed:
        a, b = before.get(name), after.get(name)
        if name == "cards":
            _diff_cards(cast("_Sections", a or {}), cast("_Sections", b or {}))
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


def _diff_cards(a: _Sections, b: _Sections) -> None:
    for section in sorted({*a, *b}):
        if a.get(section) != b.get(section):
            count = [len(cards.get(section) or []) for cards in (a, b)]
            say(f"cards.{section}: {count[0]} → {count[1]} item(s)")


def _diff_papers(a: _Works, b: _Works) -> None:
    old, new = ({work["key"]: work for work in works} for works in (a, b))
    changed = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    say(
        f"papers: +{len(new.keys() - old.keys())} \u2212{len(old.keys() - new.keys())}",
        f"~{len(changed)}" + (f" (e.g. {', '.join(changed[:5])})" if changed else ""),
    )


def render(data: Mapping[str, object]) -> str:
    """The page: page.html with the styles, modules and data inlined."""

    def joined(names: Iterable[str]) -> str:
        return "".join((ASSETS / name).read_text(encoding="utf-8") for name in names)

    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    js = js.replace("</", "<\\/")  # a '</script>' inside a field would end the block
    return (
        joined(["page.html"])
        .replace("/*ATLAS_CSS*/\n", joined(STYLES))
        .replace("/*ATLAS_JS*/\n", joined(MODULES))
        .replace("{{TITLE}}", html.escape(str(data["title"])))
        .replace("/*ATLAS_DATA*/", _DATA[0] + js + ";")
    )


def _read_config(path: Path) -> AtlasConfig:
    if not path.is_file():
        return {}
    return cast("AtlasConfig", json.loads(path.read_text(encoding="utf-8")))


class _Args(Protocol):
    dir: str
    import_summary: bool
    force: bool
    config: str | None
    out: str | None
    initial: str | None


def main(argv: list[str], world: World) -> int:
    if argv[:1] == ["--diff"]:
        try:
            _, old, new = argv
        except ValueError:
            warn("usage: atlas.py --diff OLD.html NEW.html")
            return 2
        return diff(Path(old), Path(new))
    ap = argparse.ArgumentParser(
        description="render the survey atlas page",
        epilog="atlas.py --diff OLD.html NEW.html compares two built pages",
    )
    _ = ap.add_argument("dir")
    _ = ap.add_argument(
        "--import-summary",
        action="store_true",
        help=(
            "fill empty cards.open / cards.possibilities in atlas.json from "
            "SUMMARY.md's numbered lists, then stop"
        ),
    )
    _ = ap.add_argument(
        "--force",
        action="store_true",
        help="--import-summary: replace those sections even when written",
    )
    _ = ap.add_argument("--config", help="atlas config JSON (default DIR/atlas.json)")
    _ = ap.add_argument("--out", help="output HTML (default DIR/atlas.html)")
    _ = ap.add_argument("--initial", help="note key selected when the page opens")
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    try:
        survey = Survey.open(Path(args.dir), world)
    except SurveyError as e:
        warn(str(e))
        return 1
    cfg_path = Path(args.config) if args.config else survey.files.atlas_config
    if args.import_summary:
        return import_summary(survey, cfg_path, force=args.force)
    data, errors, warnings = build(survey, _read_config(cfg_path), args.initial)
    for warning in warnings:
        warn(f"warning: {warning}")
    if errors:
        warn("\n".join(f"error: {e}" for e in errors))
        warn(f"atlas not written ({len(errors)} error(s))")
        return 1
    out = Path(args.out) if args.out else survey.files.atlas_page
    page = render(data)
    save_text(out, page)
    size = {
        name: len(cast("list[object]", data[name] or []))
        for name in ("papers", "threads", "edges", "groups")
    }
    say(
        f"wrote {out}: {size['papers']} works in {size['threads']} lanes,",
        f"{size['edges']} citation links, {size['groups']} research groups,",
        f"{len(page.encode()) // 1024} KB",
    )
    gaps = missing_views(data)
    if gaps:
        say("\n".join(["standard views missing:", *(f"  - {gap}" for gap in gaps)]))
    else:
        say("standard views: all present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
