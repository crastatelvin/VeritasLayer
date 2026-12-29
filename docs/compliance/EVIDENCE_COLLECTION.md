# Evidence collection SOP

**Purpose:** repeatable procedure for collecting, verifying and retaining SOC 2
Type I readiness evidence from the compliance center, access reviews and
supporting operational checks. This SOP supports internal readiness only; it is
not an audit or legal determination.

## 1. Roles and access

| Task | Who | Access needed |
|---|---|---|
| View frameworks/controls/gaps | Owner, Admin, Auditor, Compliance Officer, or read-scoped API key | `GET /v1/frameworks`, `GET /v1/compliance/controls` |
| Generate a compliance report | Owner, Admin or Auditor session, or read-scoped API key | `POST /v1/compliance/reports` |
| Sign a manual attestation | Signed-in Owner, Admin or Auditor (never an API key) | `POST /v1/compliance/controls/{control_id}/attest` |
| Run access review | Operator with read-only database access | `scripts/access_review.py` |
| Approve policies/exceptions | Management | Policy approval record / readiness checklist |

Use a **dedicated read-scoped API key with an expiry** for evidence collection.
Never use an Owner password/ session or an administrative API key in scripts.
Create the key in the console (`/tokens` or API-key UI) or `POST /v1/api-keys`
from an Owner/Admin session, copy it once into a secret manager or local
environment variable, and revoke it when no longer needed. Do not place keys in
shell history, files in the repository, tickets or chat.

## 2. Evidence types and cadence

| Evidence | Source | Minimum cadence |
|---|---|---|
| `soc2_subset` compliance report | `POST /v1/compliance/reports` via security center or script | Monthly during readiness; final period report before the observation date |
| Manual attestation (especially C1.2; other controls as review record) | Compliance center UI/API | Before observation date and whenever material change occurs; expiry ≤ 12 months recommended |
| Access review packet + reviewer disposition | `scripts/access_review.py` | Quarterly, after privileged staff changes, and before observation date |
| Restore drill report | `scripts/restore_drill.py` | Monthly and before releases |
| Security baseline, SBOM, dependency/secret scans | `scripts/security_scan.py`, `scripts/sbom.py`, CI | Per release/period as required |
| Vendor reviews and DPAs | Vendor register + review record | Before onboarding; annual |
| External pentest report, fix commits, retest | External vendor + [findings tracker](./PENTEST_FINDINGS.md) | Before GA and annually |
| Policy approvals, training, incident/change records | Management/HR/engineering | As they occur; reviewed at each observation |

## 3. Collect a compliance report (primary automated evidence)

1. Confirm the API is running against the intended organization and the catalog
   is synced (startup, test fixture or seed).
2. Choose the period. The API default is the last 30 UTC days ending at the next
   midnight; for Type I point-in-time evidence choose the readiness window
   (maximum period length enforced by the API is 366 days). Reporting periods
   are explicit UTC timestamps; use `--period-start` and `--period-end` for
   reproducibility.
3. Run the collector with the read-scoped key:

   ```bash
   export VERITAS_API_KEY="$(secret-tool lookup service veritaslayer evidence-key)"
   uv run python scripts/collect_compliance_evidence.py \
     --base-url https://api.example.com \
     --framework soc2_subset \
     --period-start 2026-10-01T00:00:00Z \
     --period-end 2027-01-01T00:00:00Z \
     --output /secure/evidence/2027-Q1/soc2-evidence.json
   unset VERITAS_API_KEY
   ```

   Without explicit dates, `--days N` (1–366) uses a period ending at the next
   UTC midnight, matching the API default.

4. The script calls `POST /v1/compliance/reports`, recomputes the canonical
   `report_hash` over the returned report (excluding `report_hash` and
   `ledger_event_id`) and **fails** if the hash does not match. On success the
   packet contains:
   - `kind: "veritaslayer.compliance_evidence.v1"`, `collected_at`, `base_url`,
     `framework`, `period_start`, `period_end`;
   - `report_hash_verified: true` and `export_sha256` (hash of the full report
     document);
   - the full `report` with control assessments, evidence references, gaps,
     attestations, `report_hash`, `ledger_event_id` and the non-legal
     disclaimer.
5. Verify the packet has `report_hash_verified: true` and inspect
   `report.summary` and `report.gaps`. Record the packet hash, path and period
   in the evidence register.
6. Report generation is itself recorded: the API appends
   `compliance.report_generated` to the governance ledger stream and an
   `access.logged` event (`compliance.report_generated`) to the access stream.
   Preserve `ledger_event_id` for sampling/verification. A later ledger export
   can be verified offline with `veritas-verify`.
7. If a control shows `partial` or `gap`:
   - For controls with automated checks (`CC6.1`, `CC7.2`, `CC8.1`, `A1.2`),
     the automated observation is authoritative: record the missing activity or
     fix the configuration and regenerate the report. A manual attestation does
     **not** override a failing automated check.
   - For `C1.2` (no automated check), a valid signed attestation is required;
     `gap` means no valid attestation exists for the period.
   - Record remediation action/owner/due date in the readiness checklist and
     re-run evidence collection after remediation.

The web console `/compliance` also displays controls/gaps and allows report
download for users with appropriate access.

## 4. Record a manual attestation

Use the `/compliance` control drawer or the API. Attestation requires a
signed-in human session with Owner, Admin or Auditor role; API keys are
rejected. The owner must be an active member of the organization.

```http
POST /v1/compliance/controls/{control_id}/attest
Content-Type: application/json

{
  "status": "met",
  "narrative": "Reviewed data map v0.1, access review 2026-Q4, vendor register and retention controls for the period; exceptions tracked in readiness checklist.",
  "owner_id": "<active member uuid>",
  "expires_at": "2027-12-31T00:00:00Z",
  "period_start": "2026-10-01T00:00:00Z",
  "period_end": "2027-01-01T00:00:00Z"
}
```

- The narrative is hashed; the canonical attestation payload is signed with the
  organization's signing key and returned with signature, key id and algorithm.
- The API appends `compliance.attested` governance and access events with the
  narrative hash and signature metadata (not the narrative text).
- Attestations expire; expired attestations remain visible as stale and no
  longer establish `met` for controls without automation. Re-review and
  re-attest before expiry.
- Write specific, reviewable narratives that reference the evidence documents
  and any open exceptions; do not copy generic boilerplate.

## 5. Run the access review

`scripts/access_review.py` is a read-only operator tool. It connects directly
to PostgreSQL, sets the connection read-only, and reads organization slugs,
members/roles/MFA status, API keys (metadata only), sessions counts, SSO
providers (excluding client secrets) and pending invitations. It never selects
password hashes, API-key hashes, session tokens or SSO client secrets and never
writes data.

```bash
uv run python scripts/access_review.py --format json \
  --output /secure/evidence/2027-Q1/access-review.json
uv run python scripts/access_review.py --org acme --format md \
  --output /secure/evidence/2027-Q1/access-review-acme.md
```

Run with an operator read-only connection/read replica (not the `veritas_app`
runtime role and never with an API key). `--database-url` overrides the
configured database URL; `--now` evaluates relative ages at a fixed timestamp
for repeatability. `--fail-on-exceptions` exits 1 when any medium/high exception
is present.

### Exception review and disposition

The reviewer (Owner/Admin) reviews every exception, records a disposition with
owner and due date, and stores it with the packet. Exception codes:

| Code | Severity | Meaning / typical remediation |
|---|---|---|
| `disabled_member_assigned` | high | Disabled user still has an organization membership — remove membership (operator-assisted until in-product removal exists) |
| `mfa_missing_for_required_role` | high | Role in `mfa_required_roles` lacks MFA — user enrolls; otherwise restrict/review access |
| `no_active_owner` | high | No active Owner — assign an Owner before proceeding |
| `mfa_policy_not_configured` | medium | Organization has privileged members but no `mfa_required_roles` — configure via `PUT /v1/auth/mfa-policy` or document approved exception |
| `privileged_key_without_expiry` | medium | Active key with `admin`, `policy:activate` or `payload:reveal` has no expiry — rotate to an expiring key with least scope |
| `stale_api_key` | medium | Active key unused for 90 days and older than the 7-day grace period — confirm owner and revoke/rotate |
| `sso_default_role_admin` | medium | Enabled SSO defaults new users to Admin — change default role or document compensating control |
| `expired_invitation_open` | low | Expired invitation not accepted/revoked — revoke it |
| `stale_pending_invitation` | low | Pending invitation older than 14 days — confirm need, revoke or re-issue |

The seeded demo organization (`demo-acme`) intentionally represents an
unconfigured development setup and will normally report
`mfa_policy_not_configured` and `privileged_key_without_expiry`; these are real
flags against seed data, not production evidence. Do not commit access-review
packets containing real workforce or customer email addresses to this
repository.

## 6. Supporting evidence collection

- **Restore drill:** `uv run python scripts/restore_drill.py` → retain JSON
  (backup/restore seconds, table parity, stream/event chain verification, key
  destruction replay, RTO).
- **Security baseline:** with the API running locally/staging,
  `uv run python scripts/security_scan.py --base-url <url> --json`; only
  informational HSTS/secure-cookie notices are expected on plain-HTTP localhost.
- **SBOM:** `uv run python scripts/sbom.py --output <path>` (CycloneDX); retain
  per release.
- **CI/change evidence:** GitHub check runs for release commits (backend, web,
  SDK, gitleaks, docs), pull requests/reviews and migration files.
- **Vendor reviews:** completed review records and contracts stored outside the
  repo; status in [vendor register](./VENDOR_REGISTER.md).
- **External pentest:** scope, vendor report, fix commits and retest evidence
  referenced in [pentest findings tracker](./PENTEST_FINDINGS.md); do not commit
  unsanitised exploit details.

## 7. Evidence register and retention

Store evidence outside the repository in an access-controlled location. For
each artefact record:

| Field | Example |
|---|---|
| Evidence ID | `EVD-2027-Q1-SOC2-001` |
| Collected at (UTC) | `2027-01-02T10:00:00Z` |
| Period / scope | `2026-10-01/2027-01-01`, `soc2_subset`, all organizations/one org |
| Source / command | `scripts/collect_compliance_evidence.py` / API report id |
| Integrity | `report_hash`, `export_sha256` or file SHA-256 |
| Ledger references | `ledger_event_id` for report/attestation/access event |
| Collected by | Role/name |
| Reviewed by / date | Owner/Admin/compliance reviewer |
| Storage location | Access-controlled evidence folder path |
| Exceptions / notes | Gap IDs, disposition, follow-up |

**Retention:** retain evidence and review records for at least the period
required by contract, law and the auditor; the draft policy target is seven
years. Destruct evidence only under a documented retention schedule. Evidence
packets may contain workforce/customer identifiers (email addresses, org ids)
and must be handled as confidential data.

## 8. Do / do not

- **Do** use explicit periods, verify hashes locally, revoke temporary read
  keys, and record reviewer dispositions.
- **Do** regenerate evidence after remediation instead of editing packets.
- **Do not** commit keys, access-review packets with real emails, raw pentest
  reports or customer data to Git.
- **Do not** treat a `met` status, a signed attestation or a report hash as a
  legal compliance certification; the compliance center disclaimer applies.
