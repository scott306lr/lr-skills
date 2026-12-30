# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
A survey tells its reader three things: the core papers, the latest state of the art, and
the new directions, which need not beat the state of the art yet. To find all that an
expert would list is a means, not the goal. We know it works when the surveys of
`evals/README.md`, made again by today's skill, keep more than 4 of the 10 most cited
expert papers on the broad question and all 10 on the other, and when a survey of a fast
field holds the work of its last months on the question, says up to which day it looked,
and has both parts in its summary. Then the public repo,
https://github.com/scott306lr/paper-survey, gets the result.

What results rely on:
- One grade, 1 to 5, says how much a paper matters to the question. It replaces keep,
  maybe and discard. 3 and up is in the survey; citations are followed from 4 and up.
  Within a grade, links to the papers in the survey give the order. An old survey opens
  with keep as 3 or more, maybe as 3 and discard as 2 or less.
- The answer key is human: SYNERGY+ (CC0) for the order and the grades. Its test split
  is spent, so a later choice between orders needs new data.
- Semantic Scholar refuses many requests when it is busy, however slowly we ask. So ask
  for many papers in one request, through the one queue that the machine shares.
- Files in a survey folder keep their names, and existing surveys still open.
- Python 3.10+, standard library only, macOS and Linux. No top-level `bin/`:
  claude.ai and Cowork refuse to install a plugin that has one.
- The key comes from `S2_API_KEY`, else `~/.config/s2/api_key`. Plugin `userConfig`
  is out: its secret values never reach scripts that Claude runs through Bash.
- One entry point, `scripts/survey.py COMMAND DIR ...`, always in that order:
  - `check` the key works (no DIR); `init` create or extend the survey, its years too
  - `seed` search, or add papers by id or title; `trace` follow citations
  - `show DIR VIEW` lists papers, `show DIR ID ...` gives their abstracts; `triage` grades from stdin; `set-aside` the unread tail by rule
  - `status` counts, saturation, what needs attention, `--provenance`
  - `dupes` report; `merge` fold
  - `note` scaffold; `note-set` edit; `note-find` look up; `brief` the prompt of a reader, of the web, and of who checks the summary
  - `check-notes` lint, then carry pass and thread into the survey
  - `atlas` build the page, with summary lists and research groups filled in for
    the user; `atlas-diff` compare two pages
  - `repos` live facts about code repos (no DIR)

- Blogs and documentation are evidence of another kind: read, dated and rated, and never
  graded or ranked among the papers.
- Few rules that fit any question, in place of many that fit the last failure. A change is
  judged on reviews that did not suggest it.

# Questions for you
- By the citations of Semantic Scholar, with which the bar was set, the last version keeps
  10 of 10 on the focused question and 7 on the broad one, and passes. By the counts in the
  data, which stay as they are and which `recall` goes by, it keeps 9 and 6, as the first
  version did. The one it lacks, on what antipatterns do to classes, was graded 2. The
  survey of a fast field has all that was asked. Recommended: take the goal as reached, and
  use the skill on a question of your own and correct what it hands over, as so far only
  Claude has judged what a summary is worth. It blocks the choice of the next goal.

# Next
- A whole survey with the check of the summary in it, best that one.
- The papers that match the key terms but are neither among the 1000 most cited nor the
  1000 newest are never fetched. Say so, or fetch them, if a survey is found to lack them.
