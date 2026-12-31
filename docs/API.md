# API reference (v2)

The machine-readable contract is [`docs/openapi.json`](./openapi.json) (also
served at `GET /openapi.json` and browsable at `/docs`). This page covers the
cross-cutting behaviour and groups the endpoints; the OpenAPI schema is the
source of truth for fields and status codes.

## Base URL and versioning

`https://<host>` with the `/v1` prefix. The OpenAPI contract version is
`1.0.0` in `info.version`; the product release remains `2.0.0`. The ledger event
format is versioned separately (`vl:event:v1`, reported by `GET /v1/version`).
Compatibility, deprecation headers and the freeze policy are in
[`VERSIONING.md`](./VERSIONING.md); release steps are in [`RELEASING.md`](./RELEASING.md).

## Authentication

Two mechanisms, both resolved by one dependency:

1. **Console session** - `vl_session` HttpOnly cookie from
   `POST /v1/auth/login` (or register/SSO). Cookie-authenticated mutations also
   require the double-submit `X-VL-CSRF` header (value from the readable
   `vl_csrf` cookie) and a same-origin `Origin` when one is sent.
2. **API key** - `Authorization: Bearer vl_live_...` for machine clients. Keys
   are shown once, stored hashed, and carry scopes.

```http
Authorization: Bearer vl_live_...
```

### API-key scopes

| Scope | Grants |
|---|---|
| `read` | read ledger, decisions, explanations, policies, approvals, incidents, compliance, lifecycle, webhooks, usage |
| `write` | ingest-adjacent writes: explanations, policies, approvals, incidents, retention/DSAR intake, webhook management is excluded |
| `ingest` | `POST /v1/ingest` and `POST /v1/otlp/v1/traces` |
| `policy:evaluate` | the policy hot path (API keys only) |
| `policy:activate` | activate/retire/roll back policy versions |
| `payload:reveal` | decrypt payloads (DSAR execution needs `payload:reveal` + `write`) |
| `admin` | every scope, plus API-key and webhook management and the audit log |

Human-only actions (approval decisions, compliance attestations, MFA and session
management) are never available to API keys.

## Common headers

| Header | Direction | Meaning |
|---|---|---|
| `X-Request-ID` | both | Correlates logs and error bodies; generated when absent. |
| `X-VL-CSRF` | request | Required for cookie mutations. |
| `Idempotency-Key` | request | `POST /v1/ingest` replays return the original receipts; the same key with a different body is `409 idempotency_key_reused`. |
| `Idempotent-Replayed` | response | `true` when an ingest was replayed. |
| `Retry-After` | response | Seconds to wait on `429`. |
| `X-VL-Usage-Warning` | response | Present when ingest crosses the plan soft cap. |
| `Last-Event-ID` | request | SSE reconnect cursor (see `/v1/stream`). |

## Errors

RFC 9457 `application/problem+json`:

```json
{
  "type": "https://veritaslayer.dev/errors/validation_failed",
  "title": "Validation Failed",
  "status": 422,
  "detail": "Request validation failed",
  "code": "validation_failed",
  "request_id": "req_...",
  "errors": [{"location": "body.summary", "message": "String too long", "type": "..."}]
}
```

Codes: `unauthenticated` (401), `forbidden` (403), `not_found` (404, also used to
avoid cross-tenant existence leaks), `conflict`/`idempotency_key_reused` (409),
`gone` (410, expired export), `validation_failed` (422), `rate_limited` (429),
`payload_too_large` (413), `plan_limit_exceeded` (402), `provider_unavailable`
(503), `internal_error` (500, request id only).

## Pagination

List endpoints return `{ "items": [...], "next_cursor": "..." }`. Pass
`?cursor=` back to continue; cursors are opaque and bound to the filter set.

## Endpoint groups

| Area | Endpoints |
|---|---|
| System | `GET /healthz`, `/readyz`, `/metrics`, `/v1/version` |
| Auth | `POST /v1/auth/register`, `/login`, `/logout`; `GET /v1/auth/me`; MFA `enroll`/`verify`/`disable`/`recovery-codes`; `PUT /v1/auth/mfa-policy`; sessions `list`/`rotate`/`revoke-all`; SSO `start`/`callback` and provider CRUD |
| API keys | `GET/POST /v1/api-keys`, `DELETE /v1/api-keys/{key_id}` |
| Ingest | `POST /v1/ingest`, `POST /v1/otlp/v1/traces` |
| Ledger | `GET /v1/ledger/events`, `/events/{id}`, `/streams`, `/checkpoints`, `/keys`, `/proof` |
| Decisions | `GET /v1/decisions`, `/decisions/{id}`, `/decisions/{id}/trace` |
| Explanations | `POST /v1/decisions/{id}/explain`, `GET /v1/decisions/{id}/explanations`, `GET /v1/explanations/{id}` |
| Exports | `GET/POST /v1/exports`, `GET /v1/exports/{id}`, `GET /v1/exports/{id}/download` |
| Audit log | `GET /v1/audit-log`, `GET /v1/audit-log/{event_id}` |
| Policies | `GET/POST /v1/policies`, `GET/PATCH /v1/policies/{id}`, versions, simulate, activate/retire/rollback, `POST /v1/policies/evaluate` |
| Approvals | `GET/POST /v1/approvals`, `GET /v1/approvals/{id}`, `decide`, `cancel` |
| Incidents | `GET/POST /v1/incidents`, `GET/PATCH /v1/incidents/{id}`, comments, links, export |
| Compliance | `GET /v1/frameworks`, `GET /v1/compliance/controls`, `POST .../attest`, `POST /v1/compliance/reports` |
| Data lifecycle | retention policies, legal holds (+release), DSAR intake/approve/reject/execute/bundle |
| Search | `GET /v1/search?q=&project_id=&kind=&from_time=&to_time=` |
| Real-time | `GET /v1/stream?project_id=&after=` (SSE; reconnect with `Last-Event-ID`) |
| Webhooks | `GET/POST /v1/webhooks`, `PATCH/DELETE /v1/webhooks/{id}`, `POST .../test`, `GET .../deliveries` |
| Usage | `GET /v1/usage`, `GET /v1/plan` |

## Ingest

```http
POST /v1/ingest
Authorization: Bearer vl_live_...
Idempotency-Key: <unique-uuid-per-logical-request>
Content-Type: application/json

{
  "agent": {"name": "refund-agent", "version": "1.2.0", "framework": "langgraph", "risk_class": "high"},
  "environment": "production",
  "trace": {"trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "name": "refund", "status": "ok",
            "started_at": "2026-12-23T10:00:00Z", "ended_at": "2026-12-23T10:00:01Z"},
  "spans": [{"span_id": "s1", "kind": "llm", "name": "reason", "started_at": "2026-12-23T10:00:00Z"}],
  "decisions": [{"decision_type": "refund", "subject_ref": "customer:9f2c", "outcome": "approve",
                 "risk": "medium", "summary": "Refund approved under policy 17."}]
}
```

Limits: 1,000 items / 5 MiB per request, 1 MiB per event payload, depth 32,
256 KiB per string. Payloads are redacted, compressed, encrypted and written to
object storage before the ledger row commits; the response returns one receipt
per event.

## OTLP/HTTP

`POST /v1/otlp/v1/traces` accepts `application/json` or
`application/x-protobuf` OTLP trace exports with the `ingest` permission. Spans
are grouped by trace, mapped to trace/span/decision events and answered with an
OTLP `partialSuccess` object for rejected rows (HTTP 200). See
[`examples/otel-collector.yaml`](../examples/otel-collector.yaml).

## Live tail (SSE)

`GET /v1/stream?project_id=&after=<global_seq>` returns `text/event-stream`
frames:

```
id: 1234
event: decision
data: {"global_seq":1234,"event_id":"evt_...","event_type":"decision.recorded",...}
```

`event` is the event-type prefix (`decision`, `trace`, `access`, `governance`,
`policy`, ...). Frames contain redacted projection metadata only. Heartbeats are
comments every 15 s; reconnect with `Last-Event-ID` and dedupe by `event_id`.

## Verification

Downloaded exports are ZIPs verifiable offline with `veritas-verify` - see
[`VERIFIER.md`](./VERIFIER.md).
