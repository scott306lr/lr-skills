# The commands that must pass. Any failing line refuses the push.

export UV_LOCKED=1   # fail if uv.lock does not match pyproject.toml

# Every Python file the change touches must be fully clean, old code included.
# Untouched files are left alone. $CHANGED_PY is a NUL-separated list.
xargs -0 -r uv run ruff check --config ruff.toml --ignore-noqa --force-exclude < "$CHANGED_PY"

uv run basedpyright
uv run pytest -q
