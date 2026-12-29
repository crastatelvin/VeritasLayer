# Security whitepaper

VeritasLayer is a verifiable evidence layer for AI decisions: it records what an AI system decided, proves the record was not altered, and lets a third party check that proof offline. This paper summarizes the security architecture for evaluators and auditors. Draft status: technical content complete; legal documents are separate drafts.

## 1. Design principles

- **Evidence over trust.** Every decision is an event in a per-stream SHA-256 hash chain, committed to by a signed Merkle checkpoint. A downloaded bundle verifies without contacting us.
- **Least privilege by default.** The runtime database role cannot update or delete ledger rows; forced row-level security (RLS) scopes every tenant query; human-only actions are never available to API keys.
- **Audit the auditors.** Logins, exports, downloads, reveals, policy activation, key lifecycle, membership and data-subject actions are chained in `access`/`governance` streams and readable through the audit log.
- **Honest limits.** The product states what it proves and what it does not (DESIGN §5.9, [`VERIFIER.md`](./VERIFIER.md)).

## 2. System architecture

```
SDK / OTLP ──▶ API (FastAPI) ──▶ Postgres (ledger, projections, jobs, meters)
                    │                  │
                    ├──▶ object storage (payload ciphertext, exports)
                    ├──▶ KMS / Vault (tenant KEK, checkpoint signing)
                    └──▶ worker (checkpoints, exports, retention, webhooks, simulations)
```

A modular monolith with one API process and one worker process; Postgres doubles as queue and search index. Tenant isolation is enforced by RLS (`app.org_id`) plus query-layer org scoping, and tested with a raw-SQL runtime-role suite.

## 3. Cryptography

| Element | Construction |
|---|---|
| Canonicalization | RFC 8785 JSON Canonicalization Scheme |
| Event hash | `SHA-256("vl:event:v1\\n" || prev_hash || JCS(event))` |
| Stream | Ordered chain per `(org_id, stream_id)` with server-assigned seq |
| Merkle tree | RFC 6962/9162 (inclusion and consistency proofs) |
| Checkpoint | `SHA-256("vl:checkpoint:v1\\n" || JCS(checkpoint))`, Ed25519 (default) or ECDSA P-256 |
| Payload at rest | AES-256-GCM; per-event data keys wrapped by a tenant DEK; DEK wrapped by KMS KEK |
| Redaction | Structured, default-on, before encryption; projections only hold redacted text |
| Erasure | Crypto-shredding: destroy the wrapped key, append a tombstone event |

The verifier shares the canonicalization/hash/Merkle implementation with the server, and property tests (Hypothesis mutation of single bytes, removal, reorder, truncation, forged checkpoints) exercise it directly.

## 4. Tenant isolation and access control

- Every tenant table has `RLS ENABLE` + `FORCE` with `USING` and `WITH CHECK` policies on `app.org_id`; the runtime role is non-superuser and has no `BYPASSRLS`.
- A central permission registry maps roles (Owner, Admin, Compliance Officer, Approver, Developer, Auditor, Viewer) and project grants to permissions, and every non-public route declares one; an undeclared route fails closed and the test matrix covers all routes × roles.
- Sessions are opaque tokens stored hashed, with idle and absolute expiry, rotation and revoke-all. TOTP MFA (replay-protected), one-time recovery codes, per-org MFA policy and OIDC SSO (PKCE, state, nonce, RS256 verification, JIT provisioning never granting Owner) are supported.
- API keys are stored as peppered hashes with scopes and optional project binding; they are shown once.

## 5. AI-specific controls

- **Explanations** are derived artifacts, never ledger facts: they cite evidence ids, are verified against cited evidence, abstain when unsupported and are labelled Observed/Inferred/Attested. A deterministic template explainer works with no LLM key; provider fallbacks are recorded.
- **Policies** run in a sandboxed CEL engine with cost, depth, list and timeout limits - no Python `eval` - with deterministic ordering, dry-run simulation and two-person activation.
- **Human oversight** is real: approvals require a written reason, separation of duties, role checks and signed attestations.

## 6. Supply chain and secure development

Lockfiles for Python and npm; GitHub Actions pinned by commit SHA; gitleaks over full history; pip-audit and npm audit in CI; Semgrep and CodeQL configurations; SBOM generation (`scripts/sbom.py`, CycloneDX); dependency review before merging; a non-root container image and a hardened Helm chart.

## 7. Compliance mapping (evidence, not legal advice)

| Framework | What the platform provides |
|---|---|
| EU AI Act Art. 12 | Append-only, tamper-evident logs with checkpoints, retention controls |
| Art. 13/14 | Explanations with citations; human approvals and attestations |
| Art. 19/26(6) | Retention policies, legal holds, DSAR workflows, crypto-shredding |
| Art. 72/73 | Post-market incident register with Art. 73 deadline clocks |
| GDPR | Subject hash references, access bundles, erasure with verifiable tombstones, DPA drafts |
| NIST AI RMF / ISO 42001 / SOC 2 | Control catalog mapped to automated evidence and signed attestations |

Status is always "evidence observed", never a legal compliance determination.
The [SOC 2 readiness pack](./compliance/README.md) contains the
[control narratives](./compliance/CONTROL_NARRATIVES.md),
[evidence collection SOP](./compliance/EVIDENCE_COLLECTION.md),
[readiness checklist](./compliance/SOC2_READINESS_CHECKLIST.md) and
[vendor register](./compliance/VENDOR_REGISTER.md); the
[policy set](./policies/README.md) and [legal drafts](./legal/DPIA_TEMPLATE.md)
remain pending management/counsel approval. VeritasLayer does not hold SOC 2 or
any other certification and has not completed an external penetration test.

## 8. Known limits and residual risk

- Capture honesty: the ledger proves what was recorded, not that the agent behaved as recorded.
- LLM explanations are probabilistic; they are labelled, cited, verified and can abstain.
- A database plus live KMS compromise exposes payloads - encryption at rest cannot help when the attacker holds decryption authority; KMS custody separation and break-glass controls reduce the window.
- Old backups may contain pre-shredding keys; restore procedures replay the append-only destroyed-key audit before serving traffic (drilled, see [`RUNBOOK.md`](./RUNBOOK.md)).
- Local/Community Edition key custody is weaker than cloud KMS; production refuses local keys unless explicitly opted in.
- Anchoring (RFC 3161/Rekor) is optional and off by default.

## 9. Verification

`make check` runs lint, strict typing and the test suite with coverage; the web suite runs Playwright with axe. The independent verifier is the final backstop: if you trust only the math and your pinned key, verify the bundle yourself.

Report issues per [`SECURITY.md`](../SECURITY.md).
