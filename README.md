# Recapz practice

Practice project after the Claude Code training: rebuild Recapz, a meeting notetaker
in the style of Read AI, from the Recapz design prototype.

- Prototype (UI and behaviour reference): https://claude.ai/artifact/5dS2kuzsPwZsnydb4Aj2Ji
- Feature inventory: `docs/recapz/01-feature-inventory.md`
- Backlog (approved task list): `docs/recapz/backlog.md`
- Run the demo locally, no Google sign-in and no AI keys: `docs/recapz/10-demo.md`
- Use Recapz from Claude Code or Claude Desktop (MCP): `docs/recapz/11-mcp.md`
- Deploy to staging or a single VM with Docker (migrations on release): `docs/recapz/13-deployment.md`
- Security and privacy baseline (headers, rate limits, account deletion): `docs/recapz/12-security.md`

## Status

Phase 0 (planning). No application code yet: requirements, architecture, data model and
API contract come first, then the Build Plan and Build Guide.

## Branches

- `recapz-practice`: base branch for this practice. Work happens on `feat/`, `fix/`
  or `docs/` branches created from it, merged back by pull request.
- `practice`: the Claude Code course work, unchanged.

## Course archive

The course examples (auction app, day folders, kickoff harness, hooks and skills) are
kept for reference under `archive/claude-code-course/`. They are not part of Recapz and
are not run by this branch.
