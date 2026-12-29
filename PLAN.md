# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
A user can cover a field a little more widely, see which papers matter most, and steer
the search after its first rounds; and we can show that the method is good. We know it
works when, on reviews that experts screened and that we did not tune on, the new order
finds 95% of the included papers after less reading than the order of `75f7108` (it
does: `evals/README.md`); when the grades separate what experts included from what they
left out (they do, on three reviews); when the map can be cut by importance (it can);
and when whole surveys, run by the skill, hold most of what experts included. Then
publish: the user has said yes to `scott306lr/paper-survey`, after this goal.

What results rely on:
- One grade, 1 to 5, says how much a paper matters to the question. It replaces keep,
  maybe and discard. 3 and up is in the survey; citations are followed from 4 and up.
  Within a grade, links to the papers in the survey give the order. An old survey opens
  with keep as 3 or more, maybe as 3 and discard as 2 or less.
- The answer key is human: SYNERGY+ (CC0) for the order and the grades. Its test split
  is spent for this design, so a later choice between orders needs new data.
- Semantic Scholar refuses many requests when it is busy, however slowly we ask. So ask
  for many papers in one request, through the one queue that the machine shares.
- Files in a survey folder keep their names, and existing surveys still open.
- Python 3.10+, standard library only, macOS and Linux. No top-level `bin/`:
  claude.ai and Cowork refuse to install a plugin that has one.
- The key comes from `S2_API_KEY`, else `~/.config/s2/api_key`. Plugin `userConfig`
  is out: its secret values never reach scripts that Claude runs through Bash.
- One entry point, `scripts/survey.py COMMAND DIR ...`, always in that order:
  - `check` the key works (no DIR); `init` create or extend the survey
  - `seed` search or add papers by id; `trace` follow citations
  - `show DIR VIEW` lists papers; `triage` grades from stdin; `set-aside` the unread tail by rule
  - `status` counts, saturation, what needs attention, `--provenance`
  - `dupes` report; `merge` fold
  - `note` scaffold; `note-set` edit; `note-find` look up; `brief` one reader's prompt
  - `check-notes` lint, then carry pass and thread into the survey
  - `atlas` build the page, with summary lists and research groups filled in for
    the user; `atlas-diff` compare two pages
  - `repos` live facts about code repos (no DIR)

# Questions for you
- None.

# Next
- Run whole surveys on two reviews of `evals/frames.json` with fresh sessions, score them
  with `evals recall`, put the result in `evals/README.md`, and fix what those sessions
  found awkward in the skill.
- A picture of today's map for the README, from a survey on a public topic (waiting for
  the surveys).
- Publish: the last checks, the GitHub repo, its first test run on macOS and Linux, and
  an install by the README's own commands (waiting for the rest).
