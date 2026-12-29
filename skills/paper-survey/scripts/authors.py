"""Find the research groups behind the mapped works: co-author communities.

  python3 authors.py DIR                 # writes DIR/authors.json (atlas.py reads it)
  python3 authors.py DIR --offline       # cache only: no S2 calls, no affiliations
  python3 authors.py DIR --print         # also list the groups
  python3 authors.py DIR --evidence mapped   # co-authorship from mapped works only

Works: the notes on a thread lane, the same set the atlas maps and shows.
Evidence: the papers whose co-authorship forms the groups; by default every
paper in the store (a lab with one mapped work is still a lab if the store
holds its other papers), or only the mapped works. Author ids come from the
raw S2 responses in DIR/.cache (papers.jsonl keeps names only); mapped works
missing from the cache are fetched with /paper/batch, and core authors get
affiliations, h-index and paper count from /author/batch.

Groups: label propagation over the co-author graph of the *core* authors
(authors of a mapped work with >= 2 evidence papers). Each evidence paper
adds 1/(n-1) to every pair of its n authors, so one 30-author paper does not
glue unrelated labs together. Nodes update in sorted id order and ties keep
the current label, so a rebuild gives the same groups. A one-paper author
joins the group most of their work's core authors are in; a mapped work with
no core author stays ungrouped.

Identity flags, hints for a human and never applied. S2 sometimes files two
people under one id (merge) or one person under two ids (split):
  merge  the author's survey papers fall into co-author sets that share no
         one but them; the S2 profile is far larger than its h-index
         suggests; or the profile's name differs from the byline's surname
  split  another author id on the map carries the same name
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atlas  # noqa: E402
import s2 as s2mod  # noqa: E402
import store  # noqa: E402
from world import World  # noqa: E402

MAX_ROUNDS = 50
# A profile with this many papers per h-index point (and at least MERGE_MIN_PAPERS
# papers) is more likely several people than one very prolific one.
MERGE_RATIO, MERGE_MIN_PAPERS = 12, 300


def authors_path(d: Path) -> Path:
    return d / "authors.json"


def _person_id(a: dict) -> str:
    """S2 authorId, or a name key for authors S2 left unresolved."""
    return a.get("authorId") or "name:" + re.sub(r"[^a-z]+", "", (a.get("name") or "").lower())


def cached_authors(d: Path, alias: dict[str, str]) -> dict[str, list[dict]]:
    """{canonical paperId: [{"authorId", "name"}, ...]} from every raw S2 response
    in the cache: search pages, batches, single papers, references, citations."""
    out: dict[str, list[dict]] = {}
    for fp in sorted(store.cache_dir(d).glob("*.json")):
        try:
            j = json.loads(fp.read_text())
        except (OSError, ValueError):
            continue
        rows = [j] if isinstance(j, dict) and "paperId" in j else (
            j.get("data") if isinstance(j, dict) else j)
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            for p in (row, row.get("citedPaper"), row.get("citingPaper")):
                if (isinstance(p, dict) and alias.get(p.get("paperId")) and p.get("authors")
                        and isinstance(p["authors"][0], dict)):
                    out.setdefault(alias[p["paperId"]], p["authors"])
    return out


def label_propagation(nodes: list[str], w: dict[str, dict[str, float]]) -> dict[str, str]:
    """Weighted asynchronous label propagation, deterministic: sorted update
    order, and a node keeps its label unless another label strictly wins."""
    label = {n: n for n in nodes}
    for _ in range(MAX_ROUNDS):
        changed = False
        for n in sorted(nodes):
            score: dict[str, float] = defaultdict(float)
            for m, x in w.get(n, {}).items():
                score[label[m]] += x
            if not score:
                continue
            best = max(score.values())
            if score.get(label[n], -1) >= best - 1e-12:
                continue
            new = min(l for l, v in score.items() if v >= best - 1e-12)
            if new != label[n]:
                label[n], changed = new, True
        if not changed:
            break
    return label


def split_works(person: str, works: list[str], team: dict) -> list[list[str]]:
    """A person's works grouped into sets linked by a shared co-author other than
    them. More than one set suggests two people under one id."""
    parent = {w: w for w in works}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in itertools.combinations(works, 2):
        if (set(team[a]) & set(team[b])) - {person}:
            parent[find(a)] = find(b)
    sets: dict[str, list[str]] = {}
    for w in works:
        sets.setdefault(find(w), []).append(w)
    return sorted(sets.values(), key=lambda s: (-len(s), s))


def build(team: dict[str, list[str]], evidence: dict[str, list[str]], names: dict[str, str],
          profiles: dict[str, dict], thread_of: dict[str, str], key_of: dict[str, str],
          info: dict[str, dict], today: str) -> dict:
    """Groups and people for the mapped works.
      team      {work key: [person ids]}         the mapped works
      evidence  {paperId: [person ids]}          co-authorship that forms groups
                                                 (includes the mapped works)
      key_of    {paperId: work key}              which evidence papers are mapped
      info      {paperId: {title, year, decision, cites}}  for the other papers
      profiles  {person id: S2 author record}    may be empty (offline)
      today     the day to write down"""
    papers_of: dict[str, list[str]] = defaultdict(list)
    for pid, people in evidence.items():
        for a in people:
            papers_of[a].append(pid)
    on_map = {a for ps in team.values() for a in ps}
    core = sorted(a for a in on_map if len(papers_of[a]) >= 2)
    core_set = set(core)
    w: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for people in evidence.values():
        if len(people) < 2:
            continue
        x = 1.0 / (len(people) - 1)
        for a, b in itertools.combinations([a for a in people if a in core_set], 2):
            w[a][b] += x
            w[b][a] += x
    label = label_propagation(core, w)

    works_of = {a: sorted(k for k, ps in team.items() if a in ps) for a in on_map}
    members: dict[str, list[str]] = defaultdict(list)
    for a in core:
        members[label[a]].append(a)
    gworks = {l: sorted({k for a in ms for k in works_of[a]}) for l, ms in members.items()}
    gpapers = {l: sorted({p for a in ms for p in papers_of[a]}) for l, ms in members.items()}
    order = sorted(members, key=lambda l: (-len(gworks[l]), -len(gpapers[l]), -len(members[l]), l))
    gid = {l: i for i, l in enumerate(order)}
    group_of = {a: gid[label[a]] for a in core}
    for people in team.values():             # one-paper authors follow their work's core
        votes = Counter(group_of[a] for a in people if a in group_of)
        for a in people:
            if a not in group_of and votes:
                group_of[a] = min(g for g, v in votes.items() if v == max(votes.values()))

    def affil(a):
        return [x for x in (profiles.get(a, {}).get("affiliations") or []) if x]

    def weight(a):                           # who names the group: most mapped works, then papers, then h
        return (-len(works_of[a]), -len(papers_of[a]), -(profiles.get(a, {}).get("hIndex") or 0),
                names.get(a, a))

    groups = []
    for l in order:
        ms = sorted(members[l], key=weight)
        aff = Counter(x for a in ms for x in affil(a))
        threads = Counter(thread_of[k] for k in gworks[l])
        other = sorted((p for p in gpapers[l] if p not in key_of),
                       key=lambda p: (-(info.get(p, {}).get("cites") or 0), p))
        groups.append({
            "id": gid[l],
            "label": names.get(ms[0], ms[0]) + (f" · {affil(ms[0])[0]}" if affil(ms[0]) else ""),
            "members": ms,
            "extended": sorted(a for a, g in group_of.items() if g == gid[l] and a not in core_set),
            "works": gworks[l],
            "threads": dict(threads.most_common()),
            "thread": threads.most_common(1)[0][0] if threads else None,
            "affiliations": [x for x, _ in aff.most_common(3)],
            "other": {"count": len(other),
                      "decisions": dict(Counter(info.get(p, {}).get("decision") or "untriaged"
                                                for p in other).most_common()),
                      "top": [info[p] for p in other[:5] if p in info]},
        })

    def surname(n):
        toks = re.findall(r"[a-z]+", (n or "").lower())
        return toks[-1] if toks else ""
    same_name: dict[str, list[str]] = defaultdict(list)
    for a in sorted(on_map):
        same_name[" ".join(re.findall(r"[a-z]+", names.get(a, a).lower()))].append(a)

    people = {}
    for a in sorted(on_map):
        prof = profiles.get(a, {})
        flags = []
        if a in core_set:
            sets = split_works(a, papers_of[a], evidence)
            if len(sets) > 1 and min(len(x) for x in sets) >= 2:
                flags.append(f"{len(papers_of[a])} survey papers split into {len(sets)} co-author "
                             f"sets of {'/'.join(str(len(x)) for x in sets)} that share no one else")
        pc, h = prof.get("paperCount") or 0, prof.get("hIndex") or 0
        if pc >= MERGE_MIN_PAPERS and pc > MERGE_RATIO * max(h, 1):
            flags.append(f"S2 profile lists {pc} papers at h-index {h}")
        if prof.get("name") and surname(prof["name"]) != surname(names.get(a)):
            flags.append(f"S2 profile is named {prof['name']!r}, the byline {names.get(a)!r}")
        twins = [b for b in same_name[" ".join(re.findall(r"[a-z]+", names.get(a, a).lower()))] if b != a]
        split = [f"{b}" + (f" (group {group_of[b]})" if b in group_of else "") for b in twins]
        people[a] = {"name": names.get(a, a), "works": works_of[a], "papers": len(papers_of[a]),
                     "group": group_of.get(a), "core": a in core_set, "affiliations": affil(a),
                     "hIndex": prof.get("hIndex"), "paperCount": prof.get("paperCount"),
                     "url": prof.get("url") or ("" if a.startswith("name:")
                                                else f"https://www.semanticscholar.org/author/{a}"),
                     "merge": "; ".join(flags) or None,
                     "split": (f"same name as S2 id {', '.join(split)}: one person split, or "
                               f"two people") if split else None}
    grouped = {k for g in groups for k in g["works"]}
    return {"built": today, "groups": groups, "people": people,
            "team": team, "ungrouped": sorted(set(team) - grouped)}


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="co-author research groups of the mapped works")
    ap.add_argument("dir")
    ap.add_argument("--offline", action="store_true",
                    help="use the S2 cache only (no affiliations; uncached works get no authors)")
    ap.add_argument("--print", action="store_true", help="list the groups after writing")
    ap.add_argument("--evidence", choices=["store", "mapped"], default="store",
                    help="papers whose co-authorship forms groups: the whole store (default) "
                         "or the mapped works only")
    args = ap.parse_args(argv)
    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        print(f"{d} is not initialised", file=sys.stderr)
        return 1
    meta, papers = store.load_meta(d), store.load_papers(d)
    alias = atlas.alias_map(papers)
    key_of, thread_of = {}, {}
    for n, pid in atlas.mapped_notes(d, meta.get("threads") or {}, papers):
        if pid:
            key_of[pid] = n["key"]
            thread_of[n["key"]] = n["fm"]["thread"]
    if not key_of:
        print("no mapped works: notes need a `thread:` from meta.json threads", file=sys.stderr)
        return 1
    have = cached_authors(d, alias)
    missing = [pid for pid in key_of if pid not in have]
    client = None if args.offline else s2mod.S2(world, store.cache_dir(d))
    if missing and client:
        for p in client.batch(missing, fields="paperId,authors"):
            if alias.get(p.get("paperId")) and p.get("authors"):
                have[alias[p["paperId"]]] = p["authors"]
    names: dict[str, str] = {}
    evidence = {}
    for pid, au in have.items():
        if args.evidence == "store" or pid in key_of:
            people = []
            for a in au:
                i = _person_id(a)
                names.setdefault(i, a.get("name") or i)
                if i not in people:
                    people.append(i)
            evidence[pid] = people
    team = {key: evidence.get(pid, []) for pid, key in key_of.items()}
    no_authors = sorted(k for k, ps in team.items() if not ps)
    info = {pid: {"title": r.get("title"), "year": r.get("year"), "decision": r.get("decision"),
                  "cites": r.get("citationCount") or 0} for pid, r in papers.items() if pid in evidence}
    counts = Counter(a for ps in evidence.values() for a in ps)
    core_ids = sorted({a for ps in team.values() for a in ps
                       if counts[a] >= 2 and not a.startswith("name:")})
    profiles = {}
    if client and core_ids:
        profiles = {a["authorId"]: a for a in client.author_batch(core_ids) if a.get("authorId")}
    today = time.strftime("%Y-%m-%d", time.localtime(world.now()))
    data = build(team, evidence, names, profiles, thread_of, key_of, info, today)
    data["evidence"] = {"scope": args.evidence, "papers": len(evidence)}
    authors_path(d).write_text(json.dumps(data, indent=1, ensure_ascii=False))
    flagged = [p for p in data["people"].values() if p["merge"]]
    print(f"wrote {authors_path(d)}: {len(team)} works, {len(data['people'])} authors, "
          f"{len(data['groups'])} groups from {len(evidence)} evidence papers, "
          f"{len(data['ungrouped'])} works with no repeat author, {len(flagged)} suspected merge(s)"
          + (f"; {len(no_authors)} work(s) without author data" if no_authors else "")
          + ("" if profiles or not core_ids else "; no affiliations (offline)"))
    if args.print:
        for g in data["groups"]:
            ppl = ", ".join(data["people"][a]["name"] + ("⚠" if data["people"][a]["merge"] else "")
                            for a in g["members"][:6])
            print(f"  [{g['id']:>2}] {len(g['works']):>2} works +{g['other']['count']:>3} other  "
                  f"{g['thread']}  {g['label']}: {ppl}"
                  + (" …" if len(g["members"]) > 6 else ""))
        for p in flagged:
            print(f"  ⚠ {p['name']}: {p['merge']}")
        for p in data["people"].values():
            if p["split"] and p["core"]:
                print(f"  ⇄ {p['name']}: {p['split']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
