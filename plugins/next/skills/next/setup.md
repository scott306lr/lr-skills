# Set up the gate

The gate is a local git repo that refuses any push to its `main` unless the
checks pass and a fresh reviewer calls the change clean. It assumes Python and
`uv`. For anything else, adapt `checks.sh` in step 3.

`<gate>` is the folder the installer prints. It belongs to the user, because a
gate that agents can adjust stops nothing.

1. The repo needs a `main` branch, the check tools as dev dependencies
   (`uv add --dev ruff basedpyright pytest`), and tests that pass. A new repo
   needs one real test, because pytest fails when it finds none. If existing
   tests fail or flake, stop and tell the user. Commit to `main`, then run the
   installer again if it had stopped.
2. The gate checks an export of the commit, so untracked files, data, submodules
   and Git LFS contents are missing there. Tests that need them, a GPU or a
   network must be separated from the ones the gate runs. Agree on this with the
   user.
3. Make `<gate>/checks.sh` match the repo's real commands, and show the user.
4. If there are old type errors, run `uv run basedpyright --writebaseline` and
   move `.basedpyright/` into `<gate>/rules/`. Only new errors will then block.
5. Commit the installer's changes to `CLAUDE.md` and `.claude/settings.json`, and run
   `git push gate HEAD:main`. This is the first real run.
6. In a temporary worktree, commit a file that calls `time.sleep(1)` and push it
   to the gate's `main`. It must be refused for the banned `sleep`.
7. Tell the user what passed, and this:
   - **Pause:** `touch <gate>/PAUSED`. Delete the file to resume.
   - **Overrule the gate:** `git -C <gate>/repo.git fetch . <branch>:main` merges a
     branch that was pushed there, without checks. Only the user does this.
   - **Old files:** lint covers whole files that a change touches. If one is too
     risky to clean, they can add an exception in `<gate>/rules/ruff.toml`.
   - **Backup:** the gate is on this computer only. `git push origin gate/main:main`
     publishes it, whenever they choose.
   - **Limit:** agents under their account could still edit the gate folder.
