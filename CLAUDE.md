# paper-survey

A Claude Code plugin that surveys a research field. Everything users run is in
`skills/paper-survey/` and uses only the Python standard library. `evals/` measures how
good the order of `show DIR frontier` is; run it before and after a change to that order.

## Changing code

Read `~/gate/paper-survey/rules/DESIGN.md` first and work by it. Start from `gate/main` and
merge only with `git push gate HEAD:main`. The gate folder and other remotes are
the user's to change.
