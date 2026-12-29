# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
Recommended, waiting for your yes: people other than the author install it from GitHub
and finish a survey. We know it works when the tests pass there on Linux and macOS, the
README's install commands work as written, and one other person has run a survey
without help. Give up on macOS, and say so in the README, if it needs a second way of
locking files.

What results rely on:
- Files in a survey folder keep their names and format, so existing surveys still open.
- Python 3.10+, standard library only, macOS and Linux. No top-level `bin/`:
  claude.ai and Cowork refuse to install a plugin that has one.
- The key comes from `S2_API_KEY`, else `~/.config/s2/api_key`. Plugin `userConfig`
  is out: its secret values never reach scripts that Claude runs through Bash.
- One entry point, `scripts/survey.py COMMAND DIR ...`, always in that order:
  - `check` the key works (no DIR); `init` create or extend the survey
  - `seed` search or add papers by id; `trace` follow citations
  - `show DIR VIEW` where VIEW is frontier, maybes, discarded, keeps, core or hubs
  - `triage` decisions from stdin; `discard-rest` the unread tail by rule
  - `status` counts, saturation, what needs attention, `--provenance`
  - `dupes` report; `merge` fold
  - `note` scaffold; `note-set` edit; `note-find` look up; `brief` one reader's prompt
  - `check-notes` lint, then carry pass and thread into the survey
  - `atlas` build the page, with summary lists and research groups filled in for
    the user; `atlas-diff` compare two pages
  - `repos` live facts about code repos (no DIR)

# Questions for you
- Publish? Recommendation: a public GitHub repo `scott306lr/paper-survey`, then swap
  the copy in my-toolkit for the plugin. It blocks everything below. The README's
  install commands already name that repo. The whole history goes with it, with your
  git email in each commit; no key or token is in it.

# Next
- Push to GitHub, and mend what the first run of the tests on macOS shows (waiting for
  the yes).
- Install with the README's commands from GitHub, and try the key block in zsh, the
  default shell of macOS (waiting for the push).
- Replace the skill in my-toolkit with the plugin (waiting for the push).
