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
  the copy in my-toolkit for the plugin. Others cannot install it until then, since
  my-claude-setup is private. The README's install commands already name that repo.

# Next
- Fix what the trial found in the map: works past the right edge that nobody sees, a
  year taken from S2 with a month from arXiv, mistakes in `atlas.json` that pass
  silently or end in a traceback, no credit to Semantic Scholar on the page.
- Fix what the trial found in the commands and instructions: `check-notes` passing
  with nothing read, a coverage block without the verdict, `--full` cutting the
  abstract, no place for the scope, no rule for `maybe` or for a small survey.
- Put a picture of the map in the README (waiting for the map).
