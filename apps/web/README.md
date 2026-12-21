# VeritasLayer web console (`apps/web`)

React 19 + Vite 8 + TypeScript (strict) + Tailwind v4 SPA for the VeritasLayer v2 console.

## Commands

```bash
npm install
npm run dev        # http://127.0.0.1:5173 (proxies /v1, /healthz, /readyz to :8000)
npm run typecheck  # tsc --noEmit
npm run build      # typecheck + production bundle in dist/
npm run preview    # serve dist/ on http://127.0.0.1:4173
npm run e2e        # Playwright E2E + axe (needs Postgres, migrations and roles)
```

E2E prerequisites: `make db && make migrate && make db-roles` in the repository root
(Postgres on 127.0.0.1:55432). Playwright starts the API and the Vite dev server
automatically unless they are already running.

## Structure

- `src/routes/` — TanStack Router pages: overview (`/`), decisions feed (`/decisions`), decision detail with Overview/Integrity/Raw tabs (`/decisions/$decisionId`), integrity center (`/integrity`), login (`/login`), token sheet (`/design/tokens`), 404. Filters and tabs live in the URL.
- `src/components/` — app shell, brand mark, theme toggle.
- `src/components/ui/` — design-system primitives (Button, Badge, ProvenanceChip, HashCopy, Input, Kbd, EmptyState, PageHeader).
- `src/lib/` — typed fetch wrapper (`api.ts`, RFC 9457 errors, Zod validation), theme provider, version client.
- `src/styles/` — "The Ledger" design tokens (`tokens.css`) and base styles (`app.css`).

## Design tokens

Colour, type, radius, elevation and motion live in `src/styles/tokens.css`. Components use
semantic Tailwind utilities (`bg-surface`, `text-ink`, `border-hairline`, `bg-verdict-solid`, …)
— no hard-coded hex values. Light theme is the default; dark mode is toggled via the topbar
control and persisted in `localStorage` under `vl-theme`.

## Current scope (M1.13)

Login with the real session API, app shell, decisions feed (virtualized, URL filters),
decision detail with integrity proofs, trace view and the integrity center. Explainability
(M2.6), governance (M3) and the rest of the design follow. The console never displays
placeholder metrics or fabricated data; empty and error states are explicit.
