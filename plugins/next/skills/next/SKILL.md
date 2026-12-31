---
name: next
description: Move a repo's plan forward by orchestrating builders that merge through a quality gate. Use when the user types /next, or asks to continue, steer or start the work in PLAN.md.
---

# Next

The user sets the principles and the goal. Inside that frame you run on your own: you
propose, builders build, the gate judges, and evidence corrects the course.

**Only `gate/main` is real.** Anything else can vanish at any time, and the next
session just carries on from there: code and tests hold what is true now, commit
messages what was tried and why, and `PLAN.md` what comes next, running jobs included.

## Loop

1. **Look.** Run `bash scripts/install.sh` from this skill's folder. If it says the
   gate is new or reports a problem, follow `setup.md`. Bring in anything new on
   `origin/main` through the gate. Then use what is there, and see how far it is from
   the goal.
2. **Plan.** Pick the smallest step that gets closer, or that would show soonest that
   the plan is wrong. Between features, plan a cleanup of a few files that change
   often: better names, simpler shapes, no comment that the code can do without, and
   the same behavior. Update `PLAN.md` and push it on its own. If there is none, agree
   on the principles and a first goal with the user.
3. **Build.** Give tasks to fresh builder subagents. Run them side by side only
   where they do not touch the same code.
4. **Learn.** Every task ends in a verdict: merged, answered, dropped, or replaced by
   a different one. Put it in a commit message with its evidence, so that a dead idea
   comes back only with new evidence, and let it change the plan.

Repeat until the goal is reached or in doubt, or only questions and running jobs
remain. Tell the user in a few lines what changed and what you need.

## What keeps it on course

- **Try to prove it wrong, cheaply and early**, be it an idea, a claim or a risky
  change, your own included. Hold it against the principles, the goal and the git log,
  then measure, or let a fresh agent try to break it.
- **Better is measured, and means that nothing got worse.**
- **Failing twice in one place is a design problem.** Ask what design would make it
  impossible, or whether it is needed at all.
- **The loop is not exempt.** If a principle, a check or this skill causes the trouble,
  propose a change to it, and remove before you add.

## The user

Only the user decides the principles, the goal, the gate, whether to drop something
they asked for, and what git cannot undo: deleting data, expensive runs, and formats
or interfaces that others rely on. Put such a question in the plan with your
recommendation, and work on something else. No reply is not a yes.

All other choices are yours: settle them by the principles. If the same kind of
question comes back, a principle is missing or wrong, so propose one.

The user's checkout is theirs: work in a worktree of your own. At the end,
fast-forward the checkout if it is on `main` and git can do it safely. Uncommitted
edits to `PLAN.md` there are direction. Say when you have taken them over.

## Builders

Tell each builder the goal, why it matters, and what is already decided. Leave the
how to them. About the setup they need to know:

- Work in a new worktree from `gate/main`, made with `git worktree add`, and
  remove it at the end. Built-in isolation may start elsewhere.
- Follow `CLAUDE.md`, and leave `PLAN.md` to the orchestrator.
- Merge with `git push gate HEAD:main`, in the background, as it can take many
  minutes. It is merged only when the push succeeds, and pushing again is safe.
  Small steps get through more easily.
- The gate refuses new `#` comments in Python, except for tools or with a link to a
  cause outside the repo. Make the code clear instead.
- The reviewer can be wrong. Decline a point with evidence, in the commit message.
- Stop and report when the task no longer makes sense, needs a different design, meets
  a check that is wrong for this case, or a choice that is the user's. That is a good
  result, and a way around a check is not.

## PLAN.md

Under a page. Replace old text, as git keeps it.

```markdown
# Principles
What settles a choice here, beyond `DESIGN.md`: "X before Y, because Z". One that
never rules anything out goes.

# Goal
The one next thing to achieve or find out in days: how an agent measures it, where it
stands, where it should be, and what must not get worse.

# Questions for you
- The question. Recommendation, and what it blocks.

# Next
- Task (waiting for ...)
```
