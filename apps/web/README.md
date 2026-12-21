# VeritasLayer web console (`apps/web`)

React 19 + Vite 8 + TypeScript (strict) + Tailwind v4 SPA for the VeritasLayer v2 console.

## Commands

```bash
npm install
npm run dev        # http://127.0.0.1:5173 (proxies /v1, /healthz, /readyz to :8000)
npm run typecheck  # tsc --noEmit
npm run build      # typecheck + production bundle in dist/
npm run preview    # serve dist/ on http://127.0.0.1:4173
```

## Structure

- `src/routes/` — TanStack Router pages: overview (`/`), login placeholder (`/login`), token sheet (`/design/tokens`), 404.
- `src/components/` — app shell, brand mark, theme toggle.
- `src/components/ui/` — design-system primitives (Button, Badge, ProvenanceChip, HashCopy, Input, Kbd, EmptyState, PageHeader).
- `src/lib/` — typed fetch wrapper (`api.ts`, RFC 9457 errors, Zod validation), theme provider, version client.
- `src/styles/` — "The Ledger" design tokens (`tokens.css`) and base styles (`app.css`).

## Design tokens

Colour, type, radius, elevation and motion live in `src/styles/tokens.css`. Components use
semantic Tailwind utilities (`bg-surface`, `text-ink`, `border-hairline`, `bg-verdict-solid`, …)
— no hard-coded hex values. Light theme is the default; dark mode is toggled via the topbar
control and persisted in `localStorage` under `vl-theme`.

## Current scope (M0.5)

This is the M0.5 skeleton: app shell, routing, query client, token layer and token sheet.
Auth lands in M1.4, ledger views in M1.13, explainability in M2.6, governance in M3.
The console never displays placeholder metrics or fabricated data.
