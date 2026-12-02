---
name: run-checks
description: Runs every Recapz quality check (backend ruff, format, mypy, pytest; frontend prettier, eslint, typecheck, vitest, build) and summarizes failures. Use before committing or opening a pull request.
---

# Run checks

Run the checks that CI runs, do not stop at the first failure, then summarize.

## Steps

1. For integration tests, start PostgreSQL from the repository root:
   `docker compose up -d db`. Without it they are skipped: fine for a quick run, not
   before a pull request.
2. Run the script for your shell from the repository root. Run it, do not read it.
   - Linux, macOS, Git Bash: `bash .claude/skills/run-checks/scripts/run_checks.sh`
   - Windows PowerShell: `powershell -File .claude/skills/run-checks/scripts/run_checks.ps1`
   Options: `backend` or `frontend` as the first argument runs only that side.
3. The script prints a summary table (check, pass / fail, exit code) and full output
   of each failing check above it. Report that table to the user with the first error
   line of each failure.
4. If a format check fails, run `uv run ruff format .` (in `backend/`) or
   `npm run format` (in `frontend/`) and say so.
5. If a check fails for an environment reason, read
   [references/troubleshooting.md](references/troubleshooting.md) (CRLF, missing ffmpeg,
   PostgreSQL not running, `RECAPZ_TEST_DB`, stale dependencies).
6. Never change a test only to make it pass.

## Files

- [scripts/run_checks.sh](scripts/run_checks.sh) and
  [scripts/run_checks.ps1](scripts/run_checks.ps1): run them, do not read them.
- [references/troubleshooting.md](references/troubleshooting.md): read when a check
  fails and the cause is not obvious.
