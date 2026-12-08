# Workflow, sources and settings

## Sources of truth

- Prototype: https://claude.ai/artifact/5dS2kuzsPwZsnydb4Aj2Ji. UI and behaviour must
  match it unless a decision doc says otherwise.
- `docs/recapz/`: inventory (01), requirements (02), architecture (03), data model (04),
  API contract (05), build plan (06), build guide (07), Google Cloud setup (08), AI
  providers (09), demo (10), MCP (11), security (12), deployment (13), user guide (14),
  status (15), backlog. `README.md` has the table of all docs.
- GitHub issues T01 to T45 track the work; `06-build-plan.md` lists the work items.
- `archive/claude-code-course/`: old course work, read only, never edit or run it.
- Never put unconfirmed decisions in docs as if they were agreed; mark them as proposals.

## Wrap-up decisions

- Order of work: set up CLAUDE.md and the repo rules first, then let Claude analyze the
  prototype into a plan.
- The planned extension is assumed to be a Chrome browser extension (to confirm; a
  proposal, not agreed).

## Workflow per work item

1. Read the issue, its row in `06-build-plan.md` and the docs it depends on.
2. Write a plan first (plan mode) and wait for approval before code.
3. Branch from `recapz-practice`: `feat/`, `fix/`, `chore/` or `docs/`.
4. Code with tests; run the `run-checks` skill until green.
5. Run the `reviewer` subagent on the diff; for UI work also `ui-parity`.
6. `gh pr create --base recapz-practice`, fill the PR template, link the issue
   (`Closes #N`). The user merges.

Keep only one or two processes. New team rules go into CLAUDE.md or these files, not
into new processes.

## Conventions

- Commit messages: `<type>: <short description>`, lowercase, imperative, no trailing
  period. Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`.
- No AI credit in commits and pull request descriptions: no `Co-Authored-By` trailer,
  no "Generated with/by ..." line (enforced by `.claude/hooks/guard_git.py`).
- English in code and docs. Plain ASCII only: no emoji, em dashes, curly quotes or
  arrows.
- Never push directly to `main`, `practice` or `recapz-practice`; never force push
  (also enforced by the hook).
- Never commit secrets or `.env` files.

## Tools in this repo

- Skill `run-checks`: all backend and frontend checks (`.claude/skills/run-checks/`).
- Subagent `reviewer`: review a branch diff. Subagent `ui-parity`: compare a screen
  with the prototype.

## Model use

- Planning and review: the strongest model. Coding: a mid model. Mechanical edits
  (renames, formatting, issue updates): the smallest model.

## Settings levels

Claude Code reads CLAUDE.md, skills, MCP servers and hooks at three levels:

- User: `~/.claude/` (and `~/.claude/CLAUDE.md`). Personal, all projects. Not in the repo.
- Project: `.claude/` (settings.json, skills, agents, hooks) and `CLAUDE.md`, committed
  and shared with the team. `.mcp.json` at the root is the project level for MCP.
- Local: `.claude/settings.local.json` and `CLAUDE.local.md`. Personal to this clone,
  not committed (both are in `.gitignore`).

This repo uses the project level (CLAUDE.md, `.claude/settings.json`, hooks, skill,
subagents). The local level is only for personal overrides such as a personal access
token for the Recapz MCP server; never commit it. The user level is the developer's own.
