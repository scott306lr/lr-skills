#!/usr/bin/env bash
# Make sure the repo in the current directory has an up-to-date gate.
# Run it any time. After the first run it never touches files in the repo.
set -euo pipefail

assets=$(cd "$(dirname "${BASH_SOURCE[0]}")/../assets" && pwd)
die() { echo "install: $1" >&2; exit 1; }

for tool in git jq perl uv claude; do
  command -v "$tool" >/dev/null || die "$tool is not installed."
done
root=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repo."
cd "$root"

state=ready
if repo=$(git remote get-url gate 2>/dev/null); then
  [[ -d $repo/hooks && -d ${repo%/*}/rules ]] || die "the 'gate' remote points to $repo, which is not a gate."
  gate=${repo%/*}
else
  git rev-parse -q --verify refs/heads/main >/dev/null || die "the repo needs a 'main' branch with a commit."
  gate=${GATE_HOME:-$HOME/gate}/$(basename "$root")
  [[ ! -e $gate ]] || die "$gate already exists. Set GATE_HOME to use a different place."
  mkdir -p "$gate/rules"
  git clone -q --bare "$root" "$gate/repo.git"
  cp "$assets/DESIGN.md" "$assets/ruff.toml" "$gate/rules/"
  cp "$assets/checks.sh" "$gate/"
  git remote add gate "$gate/repo.git"
  state=new
fi

# Swap a file in one step, since a push may be using the old one.
update() {
  cmp -s "$1" "$2" && return
  cp "$1" "$gate/new"
  chmod "$3" "$gate/new"
  mv "$gate/new" "$2"
  echo "Updated $2"
}
for name in new_comments.py pre-receive; do
  update "$assets/$name" "$gate/repo.git/hooks/$name" 755
done
update "$assets/ruff-base.toml" "$gate/rules/ruff-base.toml" 644
# A file identical to a shipped version has no edits of the user's.
for name in rules/DESIGN.md rules/ruff.toml checks.sh; do
  own=$gate/$name
  [[ -f $own && ! -L $own ]] || continue
  version=$(git hash-object --no-filters "$own")
  if grep -q "^$version " "$assets/shipped"; then
    update "$assets/${name#rules/}" "$own" 644
  fi
done
own=$gate/rules/ruff.toml
if [[ -f $own ]] && ! grep -qE "^extend *= *[\"']ruff-base\.toml" "$own"; then
  echo "$own does not extend ruff-base.toml, so it gets no newer rules. To get them, keep only the user's changes in it, in the form of $assets/ruff.toml."
fi
# A global core.hooksPath would silently switch the gate off.
git -C "$gate/repo.git" config core.hooksPath "$gate/repo.git/hooks"
git fetch -q gate

# Agents work in worktrees here. Keep them out of git status.
exclude=$(git rev-parse --git-common-dir)/info/exclude
mkdir -p "$(dirname "$exclude")"
grep -qsxF '.claude/worktrees/' "$exclude" || echo '.claude/worktrees/' >> "$exclude"

echo "Gate $state: $gate"
[[ $state == new ]] || exit 0

# Tell agents about the gate, and let them read the rules and push.
shown=$gate
[[ $gate != "$HOME"/* ]] || shown="~${gate#"$HOME"}"
if ! grep -qs "git push gate HEAD:main" CLAUDE.md; then
  cat >> CLAUDE.md <<EOF

## Changing code

Read \`$shown/rules/DESIGN.md\` first and work by it. Start from \`gate/main\` and
merge only with \`git push gate HEAD:main\`. The gate folder and other remotes are
the user's to change.
EOF
fi
settings=.claude/settings.json
read_rule="Read($shown/rules/**)"
if ! grep -qsF "$read_rule" "$settings"; then
  mkdir -p .claude
  [[ -e $settings ]] || echo '{}' > "$settings"
  updated=$(jq --arg read "$read_rule" \
    '.permissions.allow = ((.permissions.allow // []) + [$read, "Bash(git push gate HEAD:main)"] | unique)' "$settings")
  printf '%s\n' "$updated" > "$settings"
fi
