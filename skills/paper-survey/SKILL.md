---
name: paper-survey
description: Survey a research direction. Build a cached citation graph, triage and trace it to saturation, deep-read the core, and write the summary and an interactive atlas.
disable-model-invocation: true
---

# Paper survey

The **graph** is the map, the untriaged papers are the **frontier**, and each
round of seed, triage, and trace clears fog until the field **saturates**. Then
deep-read the core and write the summary.

**You find; the human reads.** Scripts fetch, build the graph, and rank; they
are deterministic and cached. You make every keep/discard and relevance call
yourself, run the loop to completion, and hand back one reviewable
**checkpoint**: the keep-pile, the decisions, and a prioritised reading list
for the human to correct and read from. Ask the human only for genuine inputs:
the framing question, their must-include papers, or a single batched fork when
the direction truly branches. Depth is rationed: most papers stay at Pass 1,
and only the core keep-pile earns a deep read.

## The store is the map

One folder per survey (the human names it, e.g. `./survey-spec-decoding/`):

- `papers.jsonl`: one node per paper, with the triage fields (`relevance`,
  `decision`, `pass`, `thread`) you set.
- `edges.jsonl`: `src cites dst` citation edges.
- `meta.json`: question, target, trace history, and the survey config:
  `threads` (the sub-threads, which become atlas lanes), `fields` (what every
  deep read answers), `facets` (enums every deep read sets) and `facet_rules`
  (how a reader picks each value).
- `.cache/`: raw S2 responses; a refetch hits the cache and keeps triage.
- `notes/@<citekey>.md`: per-paper deep-read notes.
- `SUMMARY.md`: the deliverable. Built later: `web-sources.md`, `atlas.json`
  (the atlas cards), `authors.json` (research groups), `atlas.html`.

## Scripts

Run `python3 <skill-dir>/scripts/<name>.py`; all stdlib-only. Each step below
names its command, and **`--help` on any script is the authority on its
flags**. Start every survey with `s2.py check`: it fails on a missing,
malformed or rejected key and names the cause. Done when it prints `OK (with
key)`; a missing key is the human's to supply, so ask for it. A key buys one
request per second across all of S2, and the scripts pace themselves to it
together and wait out a rate limit. A script that still exits on one has
spent that patience: report it and wait for the human, and run its printed
resume command once S2 answers `check` again.

## Workflow

**0. Frame the direction (with the human).** First search the working
directory for surveys, related-work files and prior-art notes already
written: the papers they cite are must-includes, and what they cover narrows
the question. Then align with the human before any seeding, asking what is
unclear and recommending an answer to each question: the survey question in one or two lines (the destination that fixes
scope), the adjacent topics in and out of scope, the must-include papers, and
what the human will do with the result. Scope found late costs a re-survey. Then `store.py init DIR` with `--question`, `--target`
(what the survey serves: the system, architecture or experiment; every
worksheet view prints it, so triage judges papers against it), the starting
`--query`s, `--field`s, `--facet`s and a `--facet-rule` per facet. Re-running
init adds to the config. Done when the human has confirmed the question,
scope and must-includes as you stated them back, however briefly they asked
for the survey, and `init` holds that framing.

**1. Seed.** `seed.py DIR --query "…"` for several distinct phrasings, since
different vocabulary surfaces different subfields; keep `--limit` at 30–50 so
Pass 1 stays cheap. Add each must-include paper with `seed.py DIR --id`. Done
when every must-include is in the store, or is one `store.py stats` lists as
not in S2: read those outside the store and name them in the footer.

**2. Pass-1 triage the frontier.** `worksheet.py DIR --frontier` ranks by
IDF-weighted connection to the keeps (`w=`), so on-topic papers sit on top;
narrow it with `--keyword`, `--exclude`, `--min-conn`, and past ~100
candidates read `--compact` and judge in batches. Record decisions with
`store.py set-many DIR`, and give every keep its sub-thread as soon as the
clusters are visible (`init --thread` defines them). A large traced tail
takes two calls, so the provenance footer says what was read:
`store.py discard-rest DIR --max-conn N --unless-title REGEX` discards the
unread low-connection tail by rule; then, once you have read every title
left, `--all --reviewed` discards the rest. **When the scope widens** (a new
thread, a newly relevant architecture), give that thread title keywords (`init
--thread-keywords`): `stats` then counts the earlier discards that match and
names the `worksheet.py --discarded` call to re-read them. Done when every
frontier paper carries a decision. The human corrects the pile at the
checkpoint, so keep moving.

**3. Trace outward.** `trace.py DIR --direction both` traces the new keeps and
skips hubs above `--max-cite`: generic canon (ReAct/CoT) whose citer pool is
off-topic noise; hubs still count as IDF-discounted `--graph` features.
Backward references surface the foundations a tight cluster of keeps shares;
forward citations surface who built on them. A fresh preprint without S2
references is traced from its arXiv HTML bibliography; when the summary says
that arXiv did not answer, run the command it prints later, and name the sources
it still lists as reference-less in the footer. Done when the trace
summary is in: its new candidates are the next step 2.

**4. Loop until saturation.** Repeat 2 and 3. `store.py stats DIR` reports
SATURATED once `--k` consecutive traced rounds (default 2) add zero new keeps;
a run that neither traced a source for the first time nor brought in a new
citation is not a round, and nothing is
known while papers wait to be judged. When it reports *stalled* (an empty round
left no untraced keeps), test it with a new phrasing (`seed.py`) or state the
streak reached in the footer instead of claiming saturation. Corroborate before trusting it: the
top `--graph` hubs are already keeps, and the last round's new keeps are
on-thesis (a drifting round calls for re-centering, see Guardrails). Cap at
5–6 rounds; hitting the cap unsaturated means the question is too broad, so
narrow it with the human. `--max-cite` and `--k` are tunable defaults, not
validated constants.

**5. Deep-read the core.** `worksheet.py DIR --core [--budget N]` shortlists
keeps below pass 2 by centrality × relevance. Extend it by hand with the two
things ranking can't judge: one central paper per sub-thread, and the
strongest counter-papers (a supporters-only set is confirmation bias).
Scaffold a note for each paper of that set with `notes.py DIR --id …`: a
brief covers every scaffolded note of its thread, so the notes you scaffold
are the papers that get read. Then fan out **one reader
per sub-thread** (6–10 papers each), all dispatched in one message, each sent
the output of `notes.py brief DIR --thread T [--focus "…"]` verbatim
([`reader-prompt.md`](reader-prompt.md) is its template). Edit frontmatter
with `notes.py set`, which validates facets and threads. Done when `notes.py
DIR --check` passes; then `notes.py DIR --sync` copies each note's pass and
thread into the store. A read that reframes the question loops back to step 2.

**5b. Non-paper sources, when the question involves tooling, systems or
practice.** The citation graph misses docs, engine flags, blogs, community
reports and benchmark suites. Dispatch the non-paper brief from
`reader-prompt.md` alongside the readers. Done when `web-sources.md` exists
and every repo it cites carries a `repos.py` row.

**6. Write `SUMMARY.md` and hand back the checkpoint.** Write the current
state of the field as one coherent account, with the verified findings folded
into the narrative and the survey mechanics in a provenance footer. Lead with
the reading list; the point is to tell the human what to read. Its sections:

- **Reading list**: the primary papers to read themselves, ranked in
  read-order, one line each on why it matters and what to look for. Draw it
  from `--core` plus the counter-papers. Tag each by freshness (*idea*: old,
  specifics dated; *evidence*: recent, current; *framing*: timeless) with
  year/setup and a watch-note.
- **The direction**: the problem, why it matters, the sub-threads.
- **Foundations**: the `--graph` hubs, one line each.
- **Key papers**: per keep, claim / evidence / place in the graph, from its
  note.
- **Open questions**: what forward-tracing shows is still moving.
- **Possibilities the survey opens**: untested directions the reading points
  to, ranked by how directly the evidence supports them.
- **Map**: link the store, paste `store.py stats DIR --provenance`, and name
  what stayed at Pass 1, so coverage is honest.

Write Open questions and Possibilities as numbered lists (`1. **Title.**
body`, citing `@notekey`), the form the atlas imports. Done when every section
is written and every number the Reading list cites is one you checked against
its source, or is marked as one reader's; then present the checkpoint for
correction: the keep-pile, the decisions, the reading list. The checkpoint is
the deliverable: offer next steps only as possibilities and leave planning
them to the human.

**7. Atlas, when the human wants an interactive view to explore or share.**
`atlas.py DIR` renders `atlas.html`: one timeline lane per thread, citation
links between the mapped works, each note's fields in a detail panel, and
seven standard tabs, filled as follows:

- **How the state of the art moved**, **Insights**, **Methods &
  benchmarks**, and a **table** (e.g. the human's ideas vs. the evidence):
  write them into `DIR/atlas.json` from SUMMARY.md's findings, citing note
  keys; `notes.py find DIR TEXT` looks a key up by method name or title.
- **Open questions** and **Possibilities**: `atlas.py DIR --import-summary`
  fills them from SUMMARY.md's numbered lists; add refs to items without any.
- **Research groups**: `authors.py DIR` finds the co-author communities
  behind the mapped works and flags author ids S2 may have merged (⚠) or
  split (⇄). Name the flagged ids to the human as hints to check.

Map one facet to marker shape and one to a ring; others become `filters`, and
one can add a `badge` after each label. Done when the build reports `standard
views: all present`; give the human the path of the page. Publish it only when
they ask to share it: as it is, with the Artifact tool. To update a published
atlas, read the live page and run `atlas.py --diff LIVE.html DIR/atlas.html`
first, so the republish changes only what you meant. A new view is a module
in `assets/atlas/` registered with `addTab()`; the `atlas.py` docstring has
the contract.

## Duplicates

A new S2 record of a work already in the store (one arXiv paper under two
paperIds, a renamed revision) folds into the paper with its arXiv id, else its
DOI, else its title and year, and its id then stands for that paper.
`store.py dupes --merge` folds older exact duplicates. `store.py dupes --fuzzy` lists near-identical titles
the heuristics miss (a one-word change, a record without its arXiv id); check
each pair and fold the real ones with `store.py merge DIR KEEP DROP`.

## Guardrails

- **The S2 licence travels with the data.** Anything published from the store
  (the atlas, a paper, a public repo holding `papers.jsonl`) credits Semantic
  Scholar, and its abstracts keep their own licences (CC BY-NC, ODC-BY).
- **S2 metadata isn't ground truth.** Counts lag, tldrs are machine-made,
  retractions aren't flagged. Abstracts are a Pass-1 filter; the human's own
  read decides the paper.
- **Weigh recency.** An older paper's time-sensitive content (results,
  baselines, "current" limitations) may be overturned; ideas and mechanisms
  endure. Forward-trace an old key paper to check its result held up, and
  state every claim's vintage.
- **Watch for drift.** An adjacent cluster (an application area, a benchmark
  ecosystem) fills the frontier with papers that cite your keeps but don't
  answer the question; the tell is a round whose new keeps are all one
  downstream sub-field. Re-center: trace only the on-thesis keeps (`--from`)
  and `--exclude` the drift cluster. "Trace all keeps" is a default; trace
  selectively when the cluster drifts.
