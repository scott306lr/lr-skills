# Principles
- Each plugin installs and works on its own, because people come for one of them.
- What is published is meant for strangers: no private paths, names or notes.

# Goal
The user's own setup runs both plugins from here, so that there is one copy of each to
maintain. Measured by `claude plugin list`, and by no `next` left in the setup repo.
The tests of both plugins must keep passing.

# Questions for you
- Which other skills belong here, if any? All of this repo is public.

# Next
- Mend `paper-survey`: after a 429 from Semantic Scholar, the processes that already wait
  still send. `_turn_at_gate` in `service.py` sleeps with the lock held, so the one that was
  refused cannot put the time off until they are through. Sleep without the lock and look
  again on waking, as PyrateLimiter and botocore do. Its test covers `alone=True` only.
- Use both plugins from here, and drop `next` from the setup repo (waiting for the survey
  that runs on the installed copy).
- A survey that the user judges: see `plugins/paper-survey/PLAN.md`.
