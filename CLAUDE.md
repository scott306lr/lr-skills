# lr-skills

A marketplace of Claude Code plugins, one folder each in `plugins/`. Installing a plugin
copies its folder alone, so it uses nothing outside it. Plugins have no `version`: Claude
Code then goes by the commit.

## Changing code

Read `~/gate/lr-skills/rules/DESIGN.md` first and work by it. Start from `gate/main` and
merge only with `git push gate HEAD:main`. The gate folder and other remotes are
the user's to change.
