# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
A whole survey on a question of the user's own, made with the check of the summary in it,
and corrected by the user. So far only Claude has judged what a summary is worth. We know
it works when the user finds the core papers, the state of the art and the new directions
right, or tells what is wrong with them.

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
- Which question? Recommended: one whose papers you know well. It blocks the goal.

# Next
- Read what the user corrects, and mend the cause in `SKILL.md` or the program.
- On a broad question the last survey found all of the 10 most cited expert papers and
  kept 6. Look at why the others were graded low.
