# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
Others can install it from https://github.com/scott306lr/paper-survey and finish a survey
without help. We know it works when its tests pass there on macOS and Linux, when the
README's own commands install it, and when a few people other than its author have used
it and said where they got stuck.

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
  - `show DIR VIEW` lists papers, `show DIR ID ...` gives them in full; `triage` grades from stdin; `set-aside` the unread tail by rule
  - `status` counts, saturation, what needs attention, `--provenance`
  - `dupes` report; `merge` fold
  - `note` scaffold; `note-set` edit; `note-find` look up; `brief` one reader's prompt
  - `check-notes` lint, then carry pass and thread into the survey
  - `atlas` build the page, with summary lists and research groups filled in for
    the user; `atlas-diff` compare two pages
  - `repos` live facts about code repos (no DIR)

# Questions for you
- Shall the copy of this skill in `my-toolkit` go, now that the plugin replaces it?
  Recommendation: yes, or two skills answer the same request. It blocks nothing here.

# Next
- Run a broad question again by the skill of today, with check-ins that a person answers:
  the one broad survey so far held 22 of the 48 papers that experts included.
- Fix what the first users report (waiting for them).
