# next

A Claude Code skill for work that takes many sessions. You set the principles and the goal.
Claude picks the next small step, gives it to a fresh builder, and learns from the result.
Nothing reaches the real `main` until it passes a gate that the builder cannot talk its way
past.

## The gate

The gate is a git repo on your computer, in `~/gate/<repo>`. A push to its `main` must pass

1. a check that it adds no `#` comments to Python code, except for tools or with a link,
   so that the code is made clear instead of explained. Old comments may stay.
2. your checks: `ruff` with a strict rule set, `basedpyright` and `pytest`, by default
3. a review by a fresh Claude that did not write the change

It is set up for Python with `uv`. For another language, change `checks.sh` in the gate.

## Install

You need Claude Code, `git`, `jq`, `perl`, `uv`, and a repo with a `main` branch. The tests
run on Linux.

```bash
claude plugin marketplace add scott306lr/lr-skills
claude plugin install next@lr-skills
```

## Use

In the repo:

```
/next:next make the parser twice as fast without changing what it accepts
```

The first run sets up the gate with you, and agrees on the principles and a goal, which it
keeps in `PLAN.md`. After that, `/next:next` alone carries on. Questions that only you can
settle wait for you in the plan.

## Good to know

- Setup adds a git remote called `gate`, a section to `CLAUDE.md`, and two permissions to
  `.claude/settings.json`: to read the rules of the gate and to push to it.
- When the plugin has an update, the next `/next:next` updates the gate too. It
  keeps your `DESIGN.md`, `ruff.toml` and `checks.sh` if you have changed them. Put
  exceptions to the lint rules in `ruff.toml`, as the rules themselves are replaced.
- Every push to the gate's `main` that changes more than the plan starts a Claude review,
  and builders are subagents. Both count towards your Claude usage.
- `touch ~/gate/<repo>/PAUSED` stops all merges until you delete the file.
- The gate stops mistakes, not malice: agents run under your account and could edit it.

## License

[MIT](https://github.com/scott306lr/lr-skills/blob/main/LICENSE)
