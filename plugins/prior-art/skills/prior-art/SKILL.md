---
name: prior-art
description: Survey how widely adopted systems solve a design problem, before building it. Use when choosing a mechanism, format, protocol or interface that other code or stored data will depend on, or when the user asks how others solve something or what the convention is.
---

# Prior art

Find the convention for the problem, who departs from it, and what our plan lacks. Look
in this codebase first, then in the libraries it already uses. If one of them solves it,
use that and stop, unless the question is whether that way is right.

If a handful of lookups settles the rest, cover the points of the survey yourself.
Otherwise fill in the brackets and send the whole brief to a research subagent, which
knows nothing but this:

```
Research task, read-only (web, `gh api`, docs). Write nothing to the repo.

## The problem
<the class of problem in the words of the field, not as our design: "how a cache learns
that its source changed", not "clear the cache in rename()">

## Our plan, and the doubt
<the design we lean towards, in two or three lines, and what we cannot yet show about it:
the case it might miss>

## Survey
1. The widely adopted systems that solve this problem, several, from different corners of
   the field: what each chooses, its bounds, and how it behaves where it falls short.
2. The approaches that each rejected, deprecated or kept opt-in, with the reason it gives.
   Look for one that dropped the approach our plan takes.
3. What our plan lacks against them, and what it has that none does.

Cite each claim with a permalink pinned to a commit SHA
(github.com/<owner>/<repo>/blob/<sha>/<path>#L<a>-L<b>), opened at that SHA, or with an
official docs page fetched now. Give each repository's stars, last push and maintenance
status from the GitHub API, checked now. Say what you could not verify, and why.

## Report
First the most adopted convention, who chose otherwise and why, and the gaps of our plan.
Then per system what it chooses, with its evidence, and the approaches abandoned. If you
find no prior art, say so and where you looked. Findings, not file dumps.
```

Open each citation yourself before the plan leans on it. Where the plan departs from the
convention, give the reason: a measured gap, or a constraint that the prior art does not
meet.
