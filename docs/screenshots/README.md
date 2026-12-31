# Product screenshots

These screenshots are generated from the seeded local `demo-acme` workspace and
contain only synthetic data. They are the current v2 release-candidate UI as of
2026-12-31.

Regenerate them with:

```bash
make db && make migrate && make db-roles && make seed
make screenshots
```

The screenshot Playwright spec is manual-only unless `VERITAS_SCREENSHOTS=1`;
normal `make e2e` runs skip it. The script starts the worker and Playwright
starts/reuses the API and Vite dev server. Do not replace these with screenshots
from a real workspace or customer data.

| Screen | File | What it shows |
|---|---|---|
| Overview | [`01-overview.png`](./01-overview.png) | Workspace status, ledger event/stream counts, API version and recent decisions |
| Decisions | [`02-decisions.png`](./02-decisions.png) | Filterable decision ledger with risk/outcome/status badges and keyset rows |
| Decision detail | [`03-decision-detail.png`](./03-decision-detail.png) | Decision evidence, trace, hashes and verification actions |
| Policies | [`04-policies.png`](./04-policies.png) | Policy list and governance entry point |
| Approvals | [`05-approvals.png`](./05-approvals.png) | Human approval inbox and separation-of-duties workflow |
| Incidents | [`06-incidents.png`](./06-incidents.png) | Incident register with regulatory deadline clocks |
| Compliance | [`07-compliance.png`](./07-compliance.png) | Framework controls, automated evidence, gaps and report actions |
| Data lifecycle | [`08-data-lifecycle.png`](./08-data-lifecycle.png) | Retention, legal holds and data-subject request workflow |
| Exports | [`09-exports.png`](./09-exports.png) | Evidence/audit-packet export history and downloads |
| Audit log | [`10-audit-log.png`](./10-audit-log.png) | Tamper-evident privileged-action log |
| Search | [`11-search.png`](./11-search.png) | Redacted full-text decision search results |
| Live tail | [`12-live-tail.png`](./12-live-tail.png) | SSE live ledger stream with redacted frames |
| Usage | [`13-usage.png`](./13-usage.png) | Plan meters and usage limits |
| Integrity | [`14-integrity.png`](./14-integrity.png) | Offline verification and checkpoint/key status |

The seeded demo intentionally has empty or partial governance data in some
areas (for example no seeded policies, approvals or incidents). Those screenshots
show the real empty states rather than staged records. Marketing copy must not
imply that every workflow has pre-seeded production data.
