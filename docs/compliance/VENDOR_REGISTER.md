# Vendor and subprocessor register (draft)

**Status: draft for management approval — vendor due diligence is not complete
for hosted-service providers.** This register records the third-party services
referenced by VeritasLayer's code and deployment artifacts, the data they may
process, and the review status as of 2026-12-29. Community Edition runs in the
customer's own infrastructure and does not require a hosted VeritasLayer
subprocessor. No hosted offering is launched and no vendor contracts/DPAs are
claimed to be executed.

Review methodology and policy requirements are in the
[Vendor Management Policy](../policies/VENDOR_MANAGEMENT_POLICY.md).

## 1. Purpose and status legend

| Status | Meaning |
|---|---|
| In use — development | Used to build/test/source the project; no customer runtime data in the repository or CI |
| Optional — disabled by default | Runtime adapter exists in code but is off unless the operator/tenant explicitly configures credentials/endpoint |
| Planned — not wired | Mentioned for a future hosted feature (for example billing); no production data flow today |
| Not used | No analytics, ad/tracking scripts or sale of data |

## 2. Runtime, infrastructure and subprocessor candidates

| ID | Vendor / service | Purpose | Data exposure | Status | Tier | Review / terms status | Next action |
|---|---|---|---|---|---|---|---|
| V-005 | Cloud infrastructure provider (AWS skeleton in `deploy/terraform`; any operator-chosen provider) | Hosted Postgres 18, S3-compatible Object Lock storage, KMS/Vault, networking | Hosted customer content ciphertext, account/audit metadata, key custody (KEK) | Planned — Terraform skeleton only, not provisioned | 1 | Not started; DPA, SCC/transfer, security review and region confirmation pending | Complete due diligence/DPA and record before any hosted environment; CE operator responsible for own infrastructure |
| V-006 | Postmark | Optional transactional email adapter (`VERITAS_EMAIL_BACKEND=postmark`) | Recipient email address, invite/password-reset link and message metadata/content | Optional — disabled by default (default is console logging in dev) | 2 | Not started; terms/DPA, retention and region review pending | Review and approve before enabling in hosted service; SMTP/self-hosted alternative available |
| V-007 | SMTP relay (operator-configured) | Optional email adapter (`VERITAS_EMAIL_BACKEND=smtp`) | Same email/link category as above | Optional — operator-configured; no vendor bundled | 2 | Depends on provider; CE operator responsible; hosted deployment requires review | Record provider/DPA in this register if operated by VeritasLayer |
| V-008 | OpenAI | Optional LLM explanation adapter (`openai`) | Redacted evidence pack and decision metadata needed for an explanation; no tools; unredacted sending off by default | Optional — disabled by default (`VERITAS_LLM_PROVIDER=none`) | 1 | Not started; DPA, retention/no-training terms and region confirmation pending | Complete review before enabling in any hosted/customer deployment; document data sent and zero-retention terms |
| V-009 | Anthropic | Optional LLM explanation adapter (`anthropic`) | Same as V-008 | Optional — disabled by default | 1 | Not started | Same as V-008 |
| V-010 | Google (Gemini) | Optional LLM explanation adapter (`google`) | Same as V-008 | Optional — disabled by default | 1 | Not started | Same as V-008 |
| V-011 | OpenAI-compatible / self-hosted endpoint (for example vLLM, Ollama, Azure OpenAI, Groq or other operator-configured URL) | Optional LLM explanation adapter (`openai_compatible`) | Same redacted evidence category; endpoint may be self-hosted or third party | Optional — operator-configured | 1 if third party; none if self-hosted | Operator must review third-party endpoint; self-hosted runs in customer/operator environment | Confirm deployment model and review before enabling |
| V-012 | Generic HTTP LLM endpoint | Optional adapter (`http`) for a tenant/operator-provided endpoint | Same redacted evidence category | Optional — operator-configured | 1 if third party | Same as V-011; outbound URL validation applies | Confirm endpoint ownership and review |
| V-013 | Sentry | Optional error tracking (`SENTRY_DSN`, package required) | Error events may include request/application metadata; off by default | Optional — disabled by default | 2 | Not started; PII/scrubbing configuration and DPA/region review pending | Configure scrubbing and complete review before enabling |
| V-014 | OpenTelemetry collector/backend | Optional trace/metric export (`OTEL_EXPORTER_OTLP_ENDPOINT`) | Operational spans/metrics; off by default; no ledger payload by design | Optional — disabled by default | 2 | Not started; operator/hosted backend review pending | Review backend and data fields before enabling |
| V-015 | Stripe | Planned hosted billing checkout/portal/webhooks (M5.2) | Billing contact/payment metadata (not ledger payload content) | Planned — not wired | 2 | Not implemented; DPA/terms review required before launch | Review during M5.2 implementation |

Notes:

- **Customer-controlled services are not VeritasLayer subprocessors:** a
  customer's own identity provider (for SSO), self-hosted Kubernetes/cloud,
  Postgres, object storage or KMS run in the customer's environment. In a
  hosted offering, VeritasLayer's selected infrastructure provider is a
  subprocessor and requires the review above.
- **LLM default:** the deterministic template explainer makes no external call.
  When any external provider is configured, only the redacted evidence pack and
  necessary metadata are sent unless the tenant explicitly enables
  `allow_unredacted_to_llm` (off by default, Admin confirmation required);
  provider/model/region metadata is recorded on the explanation artifact.
- **No telemetry or analytics in the console:** no advertising, tracking or
  customer-data sale is built into the product.

## 3. Development and supply-chain services

These services do not receive customer runtime data but are part of the
software supply chain and are reviewed under Tier 3 controls.

| ID | Service | Purpose | Data exposure | Status | Tier | Controls / review status | Next action |
|---|---|---|---|---|---|---|---|
| V-001 | GitHub | Source hosting, pull requests, Actions CI, secret scanning, CodeQL configuration | Source code, commit/CI metadata (no customer data in repository) | In use — development | 3 | Actions pinned by commit SHA; CI runs tests/scans; org security settings (2FA, branch protection, app access) review evidence pending | Record org security settings and branch protection as readiness evidence |
| V-002 | npm registry | JavaScript/TypeScript dependencies for web and SDK | Build dependencies only | In use — development | 3 | `package-lock.json` committed; `npm ci` + `npm audit` in CI; SBOM includes npm components | Review lockfile updates; document license policy exception process |
| V-003 | Python Package Index / uv index | Python workspace dependencies (API, verifier, SDK, tooling) | Build dependencies only | In use — development | 3 | `uv.lock` committed; `pip-audit` in CI; SBOM includes PyPI components | Continue lockfile audits; record index/security posture |
| V-004 | Container base image registries (Docker Hub / GHCR) | Base images referenced by `deploy/Dockerfile.api` (python:3.14-slim), `deploy/Dockerfile.web` (node:26-bookworm, nginx:1.29-alpine) and `deploy/compose.yaml` (postgres:18) | Runtime image layers only; no customer data layered into images | In use — deployment artifacts | 3 | Images pinned by tag; non-root runtime checks; CI pgvector/pgvector:pg18 service; **digest pinning and image scanning are open** | Not applicable until hosted build; record digest policy and scan before publishing images |

## 4. Review methodology

1. **Identify the data flow.** Engineering documents purpose, data categories,
   whether logging in transit/at rest occurs, endpoint/region and which
   product feature enables it. If uncertain, treat as Tier 1 until reviewed.
2. **Tier the vendor** under the Vendor Management Policy (Tier 1 critical,
   Tier 2 important, Tier 3 low/supply chain).
3. **Collect due diligence evidence** proportionate to tier:
   - security programme overview and certifications or explicit statement that
     none exist; most recent independent test summary/availability;
   - encryption in transit/at rest, access control and personnel practices;
   - incident notification, breach history and business continuity;
   - subprocessor list and change notification;
   - data retention/deletion, data residency and transfer mechanism;
   - contracts: DPA, security terms, breach notice, audit/assurance
     cooperation, termination/data return; SCCs/UK addendum if required;
   - for LLM providers: whether data is used for training, retention period,
     zero-retention/no-training options, region and data sent;
   - for emailed links: which fields appear in message content and logs.
4. **Record the decision** (approved, approved with conditions, rejected) with
   conditions and expiry; management approves Tier 1/2.
5. **Publish and track:** add to the Trust Center subprocessor list (hosted
   offering), monitor advisories/changes, and re-review annually or at renewal.
6. **Offboard:** revoke credentials, confirm deletion/return, update register
   and notify customers where the DPA requires.

## 5. Review record template

```text
Vendor ID / name:
Service and feature flag:
Reviewer / approver (management for Tier 1–2):
Review date / next review date:
Tier (1/2/3):
Data categories and processing locations:
Documents reviewed (security page, report, DPA, SCCs, subprocessor list):
Findings and conditions:
Decision: approved / approved with conditions / rejected
Contract / DPA reference and storage location:
Subprocessor publication updated: yes/no/not applicable
```

## 6. Current gaps

- Hosted cloud provider, email, LLM, error-tracking and billing vendors have
  no completed due-diligence record or executed DPA in this repository.
- Optional adapters remain disabled by default; enabling one without a recorded
  review is a policy violation.
- Container image digests, automated image scanning and GitHub organization
  security settings evidence need to be recorded before public images/release
  publishing.
- No customer data is processed by a hosted VeritasLayer service today;
  Community Edition operators are responsible for their own infrastructure and
  third-party choices.
