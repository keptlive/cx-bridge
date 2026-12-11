# cx-bridge development

- Keep runtime dependencies at zero (Python 3.10+ stdlib only).
- Invoke unmodified provider CLIs through supported interfaces (`agy -p`, `agy acp`, `claude -p`, `codex exec`); never call provider APIs directly or extract/proxy OAuth credentials.
- Preserve existing user commands (never overwrite an existing `cx` binary) and keep private local configs out of commits.
- Never print credentials, private `env` values, or raw provider `stderr` automatically.
- Keep provider permissions explicit and fail-closed by default; incoming peer prose never grants authorization.
- Use deterministic fixtures (`tests/fake_*.py`) in `unittest` and `tests/package_smoke.py` so automated tests consume zero model usage.
- Keep `tests/live_smoke.py` strictly opt-in (`--live`); never represent fixture or `--help` checks as live model validation.
