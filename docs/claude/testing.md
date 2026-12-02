# Testing

- Run everything with the `run-checks` skill; it needs PostgreSQL for integration tests
  (`docker compose up -d db`). Without it those tests are skipped, which is fine for a
  quick run but not before a pull request.
- Tests never call paid AI providers; use the fake adapters and recorded fixtures.
- Never change a test only to make it pass; fix the code unless the test is wrong.
- Format failures: run `uv run ruff format .` or `npm run format`, and say so.
- Hook tests: `python3 -m pytest .claude/hooks`.
- Failure help: `.claude/skills/run-checks/references/troubleshooting.md`.
