# Direction
A literature-survey skill that anyone with Claude Code can install and use, with a
small interface over deep modules, so that both people and agents find it easy.

# Goal
A stranger can install the plugin, set up their Semantic Scholar key from the
README alone, and run a survey. We know it works when an install into an empty
Claude config does this with a real key. Give up on a part of the redesign if it
cannot keep the behavior the tests pin.

What results rely on:
- Files in a survey folder keep their names and format, so existing surveys still open.
- Python 3.10+, standard library only, macOS and Linux. No top-level `bin/`:
  claude.ai and Cowork refuse to install a plugin that has one.
- The key comes from `S2_API_KEY`, else `~/.config/s2/api_key`. Plugin `userConfig`
  is out: its secret values never reach scripts that Claude runs through Bash.
- One entry point, `scripts/survey.py COMMAND DIR ...`, always in that order:
  - `check` the key works (no DIR); `init` create or extend the survey
  - `seed` search or add papers by id; `trace` follow citations
  - `show DIR VIEW` where VIEW is frontier, discarded, keeps, hubs or core
  - `triage` decisions from stdin; `discard-rest` the unread tail by rule
  - `status` counts, saturation, what needs attention, `--provenance`
  - `dupes` report; `merge` fold
  - `note` scaffold; `note-set` edit; `note-find` look up; `brief` one reader's prompt
  - `check-notes` lint, then carry pass and thread into the store
  - `atlas` build the page, with summary lists and research groups filled in for
    the user; `atlas-diff` compare two pages
  - `repos` live facts about code repos (no DIR)

# Questions for you
- Publish? Recommendation: a public GitHub repo `scott306lr/paper-survey`, then swap
  the copy in my-toolkit for the plugin. Others cannot install it until then, since
  my-claude-setup is private. The README's install commands already name that repo.

# Next
- Land one injected `World` for network and clock (branch `network-world-2`, being
  corrected after review).
- One deep `Survey` class owns the folder: loading, saving, ids, duplicates and
  config. No other module knows file names or JSON layout. A draft is the last
  commit of branch `survey-store`. It also has to end these data losses: a U+2028 or
  U+0085 in an abstract makes the store unreadable, and triage done while a trace or
  seed runs is overwritten (waiting for `World`).
- Replace the nine scripts' own command lines with `survey.py`, and rewrite
  `SKILL.md` around the new commands (waiting for `Survey`).
- Trial as a stranger: install into an empty config, small real survey, a picture of
  the map in the README, fix what hurts (waiting for all above).
