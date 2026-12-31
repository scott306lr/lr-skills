"""atlas.json: what a person writes about the map.

To add a key, add it to AtlasConfig with its help: `read` and FORMAT go by that.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Literal,
    TypedDict,
    cast,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from paper_survey.dates import DATE
from paper_survey.folder import SurveyError
from paper_survey.notes import is_label_of, read_notes, survey_fields

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping

    from paper_survey.folder import Survey
    from paper_survey.frame import Facet
    from paper_survey.works import Work


@dataclass(frozen=True)
class _Name:
    notation: str
    what: str


_WORK = _Name("KEY", "note on the map")
_ANY = _Name("KEY|ID", "note of the survey")
_THREAD = _Name("THREAD", "thread of the survey")
_FIELD = _Name("FIELD", "field of the notes")
_FACET = _Name("FACET", "facet of the survey")
_VALUE = _Name("VALUE", "value of the facet")
_DATE = _Name("YYYY-MM-DD", "date like 2026-01-31")

_Work = Annotated[str, _WORK]
_Any = Annotated[str, _ANY]
_Thread = Annotated[str, _THREAD]
_Field = Annotated[str, _FIELD]
_Facet = Annotated[str, _FACET]
_Value = Annotated[str, _VALUE]
_Date = Annotated[str, _DATE]
_Label = Annotated[str, "in place of the name of the facet"]


class _Style(TypedDict):
    facet: _Facet


class Shape(_Style, total=False):
    label: _Label
    map: dict[_Value, Literal["circle", "diamond", "half", "square", "dot"]]


class Ring(_Style, total=False):
    label: _Label
    solid: Annotated[list[_Value], "values with a solid ring"]
    dashed: Annotated[list[_Value], "values with a dashed one"]


class Badge(_Style, total=False):
    label: _Label
    map: dict[_Value, str]


class Filter(_Style, total=False):
    label: _Label


class Card(TypedDict, total=False):
    title: str
    body: str
    thread: Annotated[_Thread, "gives the card its colour"]
    refs: Annotated[list[_Work], "the works it rests on"]


class Row(TypedDict, total=False):
    cells: list[str | float]
    refs: list[_Work]


class Table(TypedDict, total=False):
    title: Annotated[str, "the title of the tab"]
    columns: list[str]
    rows: list[Row]


class Cards(TypedDict, total=False):
    sota: Annotated[
        list[Card], "in place of the list under State of the art in SUMMARY.md"
    ]
    directions: Annotated[list[Card], "in place of the list under New directions"]
    progression: Annotated[
        dict[_Thread, list[tuple[_Work, str]]],
        "how the state of the art moved, step by step",
    ]
    progressionTitle: Annotated[str, "another title for that tab"]
    insights: list[Card]
    open: Annotated[list[Card], "in place of the list under Open questions"]
    possibilities: Annotated[
        list[Card], "in place of the list under Possibilities, which older ones have"
    ]
    methods: Annotated[list[Card], "methods and benchmarks"]
    methodsTitle: Annotated[str, "another title for that tab"]
    table: Annotated[Table, "any table, such as ideas against evidence"]


class AtlasConfig(TypedDict, total=False):
    title: Annotated[str, "the heading of the page"]
    eyebrow: Annotated[str, "the small line above it, else the question"]
    lede: Annotated[str, "the lines below it"]
    footer: Annotated[str, "the last lines of the page"]
    initial: Annotated[_Work, "the work that is open at first"]
    shape: Annotated[Shape, "a facet as the shape of a marker"]
    ring: Annotated[Ring, "a facet as the ring around it"]
    badge: Annotated[Badge, "a facet as a sign after its label"]
    filters: Annotated[
        list[Filter], "more facets to filter by, next to those of the three above"
    ]
    background_threads: Annotated[
        list[_Thread], "lanes of works that need no deep read"
    ]
    detail: Annotated[
        list[_Field],
        "what to show of a note, else Problem, the survey's own, Claim, Limitations",
    ]
    shorts: Annotated[
        dict[_Any, str],
        "the label of a work, else the name in its title or its authors",
    ]
    roles: Annotated[dict[_Any, str], "its role in the field"]
    dates: Annotated[dict[_Any, _Date], "or YYYY-MM or YYYY; else as S2 says"]
    cards: Annotated[Cards, "the tabs below the map"]


EXAMPLE = """\
{
  "title": "Speculative decoding at large batch sizes",
  "shape": {"facet": "control", "map": {"fixed": "circle", "adaptive": "diamond"}},
  "ring": {"facet": "evidence", "solid": ["measured"], "dashed": ["modelled"]},
  "roles": {"smith2025fast": "First to tie the draft length to the batch size"},
  "cards": {
    "progression": {"A": [["smith2025fast", "Look the length up in a **table**"],
                          ["jones2026tuned", "Correct the table online"]]},
    "insights": [{"title": "Both want the same spare compute",
                  "body": "A rejected token costs real work [@smith2025fast].",
                  "thread": "A", "refs": ["smith2025fast", "jones2026tuned"]}],
    "table": {"title": "Options", "columns": ["Option", "Speedup"],
              "rows": [{"cells": ["Table", "1.3x"], "refs": ["smith2025fast"]}]}
  }
}
"""


def _split_annotations(form: object) -> tuple[object, tuple[object, ...]]:
    if get_origin(form) is Annotated:
        plain, *notes = cast("tuple[object, ...]", get_args(form))
        return plain, tuple(notes)
    return form, ()


def _inside(form: object) -> tuple[object, ...]:
    return cast("tuple[object, ...]", get_args(form))


def _name(form: object) -> _Name | None:
    return next((n for n in _split_annotations(form)[1] if isinstance(n, _Name)), None)


def _keys(block: object) -> dict[str, object]:
    hints = get_type_hints(cast("type", block), include_extras=True)
    return cast("dict[str, object]", hints)


def _is_keyed_by_work(form: object) -> bool:
    plain, _ = _split_annotations(form)
    return get_origin(plain) is dict and _name(_inside(plain)[0]) is _ANY


def _required_keys(block: object) -> frozenset[str]:
    return cast("type[_Style]", block).__required_keys__


def _notation(form: object) -> str:
    plain, _ = _split_annotations(form)
    name, origin = _name(form), get_origin(plain)
    parts = [_notation(part) for part in _inside(plain) if origin is not Literal]
    if name:
        return name.notation
    if is_typeddict(plain):
        return cast("type", plain).__name__.upper()
    if origin is Literal:
        return "|".join(map(str, _inside(plain)))
    if origin is dict:
        return f"{{{': '.join(parts)}, ...}}"
    if origin is list:
        return f"[{parts[0]}, ...]"
    if origin is tuple:
        return f"[{', '.join(parts)}]"
    return " or ".join(parts) or ("TEXT" if plain is str else "NUMBER")


def _typed_dicts_in(form: object) -> Iterator[object]:
    plain, _ = _split_annotations(form)
    if is_typeddict(plain):
        yield plain
    inner = _keys(plain).values() if is_typeddict(plain) else _inside(plain)
    for part in inner:
        yield from _typed_dicts_in(part)


def _described() -> str:
    lines: list[str] = []
    for block in dict.fromkeys(_typed_dicts_in(AtlasConfig)):
        if lines:
            lines += ["", _notation(block)]
        for key, form in _keys(block).items():
            helps = [
                note for note in _split_annotations(form)[1] if isinstance(note, str)
            ]
            if key in _required_keys(block):
                helps.append("always needed")
            lines.append("  # ".join([f"  {key:18} {_notation(form)}", *helps]))
    return "\n".join(lines)


SEE_FORMAT = "`survey.py atlas --help` shows how to write atlas.json"
FORMAT = f"""\
atlas.json, in the folder of the survey, holds what only a person can say about the map.
It is optional, and so is almost every key in it:

{_described()}

A KEY is the name of a note without '@' and '.md', and note-find looks one up. An ID is
that of a paper, read or not, as `show` lists it or in full. The text
of a card, a step or a cell may use **bold**, `code` and [@KEY], a link to that work.

Example:

{EXAMPLE}"""


_NAMES_IN_MESSAGE = 12
_CHARS_IN_MESSAGE = 40


def _shown(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= _CHARS_IN_MESSAGE else f"{text[:_CHARS_IN_MESSAGE]}…"


def _without_nulls(value: object) -> object:
    if isinstance(value, dict):
        rows = cast("dict[str, object]", value).items()
        return {key: _without_nulls(part) for key, part in rows if part is not None}
    if isinstance(value, list):
        return [_without_nulls(part) for part in cast("list[object]", value)]
    return value


class _Check:
    def __init__(self, survey: Survey, works: Collection[Work]) -> None:
        config, notes = survey.config, read_notes(survey)
        self._survey: Survey = survey
        self._key_of_paper: dict[str, str] = {
            work.paper.id: work.key for work in works if work.paper
        }
        labels = (label for n in notes for label in (*n.fields, *n.interrogation))
        self._facets: Mapping[str, Facet] = config.facets
        self._known: dict[_Name, Collection[str]] = {
            _WORK: [work.key for work in works if work.note],
            _ANY: [note.key for note in notes],
            _THREAD: config.threads,
            _FACET: config.facets,
            _FIELD: dict.fromkeys([*survey_fields(config), *labels]),
        }

    def _key(self, name: str) -> str:
        if name in self._known[_ANY]:
            return name
        pid = self._survey.find(name).id
        return self._key_of_paper.get(pid, pid)

    def by_key(self, said: Mapping[str, str]) -> dict[str, str]:
        """What is said of a paper by its ID still holds once a note gives it a key."""
        return {self._key(name): text for name, text in said.items()}

    def _named_twice(self, names: Iterable[str], at: str) -> Iterator[str]:
        first: dict[str, str] = {}
        for name in names:
            try:
                key = self._key(name)
            except SurveyError:
                continue  # `_misnamed` tells of it
            if first.setdefault(key, name) != name:
                yield f"{at}: {first[key]!r} and {name!r} are one work, so keep one"

    def mistakes(
        self, value: object, form: object, at: str = "", facet: object = None
    ) -> Iterator[str]:
        """`at` is the place of the value in the file, such as `cards.open[0]`, and
        `facet` is the one whose values may stand there."""
        plain, _ = _split_annotations(form)
        inner, origin = _inside(plain), get_origin(plain)
        here = at or "atlas.json"
        plain_kinds = inner if origin is UnionType else (plain,)
        block = is_typeddict(plain)
        want = f"{{{', '.join(_keys(plain))}}}" if block else _notation(form)
        misfit = f"{here}: want {want}, got {_shown(value)}"
        if isinstance(value, dict) and (block or origin is dict):
            stated = cast("dict[str, object]", value)
            keys = _keys(plain) if block else {}
            if not keys and _name(inner[0]) is _ANY:
                yield from self._named_twice(stated, here)
            if keys:
                facet = stated.get("facet")
                lacks = sorted(_required_keys(plain) - stated.keys())
                yield from (f"{here}: needs {key!r}" for key in lacks)
            for key, part in stated.items():
                where = f"{at}.{key}" if at else key
                if not keys:
                    yield from self._misnamed(key, _name(inner[0]), here, facet)
                    yield from self.mistakes(part, inner[1], where, facet)
                elif key in keys:
                    yield from self.mistakes(part, keys[key], where, facet)
                else:
                    yield f"{here}: no key {key!r} here (allowed: {', '.join(keys)})"
        elif isinstance(value, list) and origin in {list, tuple}:
            parts = cast("list[object]", value)
            forms = inner * len(parts) if origin is list else inner
            if len(forms) != len(parts):
                yield misfit
                return
            for i, (part, part_form) in enumerate(zip(parts, forms, strict=True)):
                yield from self.mistakes(part, part_form, f"{at}[{i}]", facet)
        elif isinstance(value, str) and str in plain_kinds:
            yield from self._misnamed(value, _name(form), here, facet)
        elif isinstance(value, bool) or not (
            (origin is Literal and value in inner)
            or (float in plain_kinds and isinstance(value, int | float))
        ):
            yield misfit

    def _misnamed(
        self, text: str, name: _Name | None, at: str, facet: object
    ) -> Iterator[str]:
        if not name:
            return
        known = self._known.get(name, ())
        if name is _VALUE:
            if not isinstance(facet, str) or facet not in self._facets:
                return  # that is a mistake of the facet, told of there
            known = self._facets[facet].values
        fits = text in known
        if name is _FIELD:
            fits = any(is_label_of(label, text) for label in known)
        if name is _DATE:
            fits = DATE.fullmatch(text) is not None
        if fits:
            return
        few = len(known) <= _NAMES_IN_MESSAGE
        offer = known if few else difflib.get_close_matches(text, known)
        hint = f" ({'there are' if few else 'close'}: {', '.join(offer)})"
        if not offer:
            hint = ""
        if name is _WORK and text in self._known[_ANY]:
            hint = " (it is on no thread, and its paper is not in the survey)"
        if name is _ANY:
            try:
                _ = self._key(text)
            except SurveyError as e:
                hint += f", and {e}"
            else:
                return
        yield f"{at}: {text!r} is no {name.what}{hint}"


def read(survey: Survey, works: Collection[Work]) -> AtlasConfig:
    """`works` are those on the map. What the file says of one by the ID of its paper is
    here under its key. Raises SurveyError with every mistake in the file."""
    path = survey.files.atlas_config
    if not path.is_file():
        return {}
    try:
        said = cast("object", json.loads(path.read_text(encoding="utf-8")))
    except ValueError as e:
        msg = f"{path} is no valid JSON: {e}\n{SEE_FORMAT}"
        raise SurveyError(msg) from e
    stated = _without_nulls(said)
    check = _Check(survey, works)
    mistakes = list(check.mistakes(stated, AtlasConfig))
    if mistakes:
        count = f"atlas not written: {len(mistakes)} mistake(s) in {path}"
        raise SurveyError("\n".join([*mistakes, count, SEE_FORMAT]))
    cfg = cast("dict[str, object]", stated)
    for key, form in _keys(AtlasConfig).items():
        if key in cfg and _is_keyed_by_work(form):
            cfg[key] = check.by_key(cast("dict[str, str]", cfg[key]))
    return cast("AtlasConfig", cast("object", cfg))
