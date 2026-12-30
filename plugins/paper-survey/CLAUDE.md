# paper-survey

A Claude Code plugin that surveys a research field. Everything users run is in
`skills/paper-survey/` and uses only the Python standard library. `evals/` measures
by the decisions of experts how good the order of `show DIR frontier` is, the grades and
whole surveys; run it before and after a change to one of these.

## Changing code

Read `~/gate/paper-survey/rules/DESIGN.md` first and work by it. Start from `gate/main` and
merge only with `git push gate HEAD:main`. The gate folder and other remotes are
the user's to change.
