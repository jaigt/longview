# Releasing

Claude Code decides whether an installed plugin is out of date by its version number, not by the
commit. A push to `main` with the version unchanged reaches nobody: `claude plugin update` reports
"already at the latest version".

So every change that should reach users bumps the version in three files, which
`tests/test_packaging.py` keeps equal, and then refreshes the lock file:

- `pyproject.toml`
- `.claude-plugin/plugin.json`
- `adapters/cowork/plugin/.claude-plugin/plugin.json`

```
uv lock
uv run pytest -q
git tag vX.Y.Z && git push origin main vX.Y.Z
```

Users then run `claude plugin marketplace update longview`, `claude plugin update longview@longview`
and `uv tool upgrade longview`.
