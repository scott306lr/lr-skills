# Principles
- Each plugin installs and works on its own, because people come for one of them.
- What is published is meant for strangers: no private paths, names or notes.

# Goal
Anyone can install `next` and `paper-survey` from this repo, and who has `paper-survey`
from its old repo keeps getting updates. Measured by an install and an update from GitHub
with an empty Claude config. The tests of both plugins must keep passing.

# Questions for you
- Publish this repo? It blocks the goal.
- Turn the old `paper-survey` repo into a pointer to this one? Recommended, after publishing.
- Which of the other skills belong here? Recommended: `clean-design` next, as it is general.

# Next
- Narrow the permission that the installer of `next` grants. `Bash(git push gate *)` also
  allows `--receive-pack=COMMAND`, which runs any program without asking.
- After publishing: use both plugins from here, and drop `next` from the setup repo.
- A survey that the user judges: see `plugins/paper-survey/PLAN.md`.
