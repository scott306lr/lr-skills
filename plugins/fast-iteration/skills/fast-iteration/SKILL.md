---
name: fast-iteration
description: Get the most insight per hour from experiments. Use when planning, running or judging experiments that cost real time or compute, such as benchmarks, training runs, evals, sweeps and profiling, or when deciding which one to run next.
---

# Fast iteration

What counts is insight per hour, not runs finished.

- **Know which decision a run feeds.** Say what you expect, with a number if you can,
  and what each outcome would change. If nothing would change, skip the run. A wrong
  prediction shows where your picture of the system is wrong.
- **Take the cheapest evidence that could change the decision:** a calculation, an old
  log, an isolated test, a small slice. Rank by what you learn per hour, not by ease.
- **Try a piece first** when losing the run would hurt or you cannot estimate its cost.
  Include the longest inputs, since failures hide there. Project the full cost, then
  run, shrink or drop it.
- **Cheap evidence may not transfer.** Say what the small version leaves out, and check
  the winner at real scale before relying on it.
- **Look early for failure, not for success.** Stop a run that is broken or can no
  longer matter. Fix the number of repeats before you claim a win, because checking
  until it looks good finds wins that are not there.
- **A difference is real only beyond what identical runs show.** Use the same inputs,
  alternate the versions, and count how many variants you tried.
- **Record every run where the project keeps its notes,** failures too: what ran, what
  you expected, what happened, what you decided. Explain surprises before moving on.
