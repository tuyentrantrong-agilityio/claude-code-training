# Frontend

- Stack: React, TypeScript (strict), Vite, Tailwind.
- From `frontend/`: `npm install`, `npm run dev`.
- Checks: `npm run format:check`, `npm run lint`, `npm run typecheck`, `npm run test`,
  `npm run build`. End to end: `npm run e2e` (needs the setup in `testing.md`).
- Server state goes through the small `useLoad` hook (`src/lib/useLoad.ts`).
- Components are named after the prototype; UI must match it (use the `ui-parity`
  subagent before the pull request and list differences in the PR description).
