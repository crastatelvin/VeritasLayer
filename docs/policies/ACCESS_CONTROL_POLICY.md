# Access Control Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Security function (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual, or after a material identity change |
| Scope | Workforce, contractors, service accounts, API keys, SSO and tenant users |

## 1. Purpose

Ensure access to VeritasLayer systems and customer data is authorized, least
privilege, authenticated, logged and periodically reviewed.

## 2. Identity and role model

- Every person uses a unique identity; shared credentials are prohibited.
- Organization roles are `owner`, `admin`, `compliance_officer`, `approver`,
  `developer`, `auditor` and `viewer`, mapped centrally in
  [`identity/permissions.py`](../../apps/api/veritas_api/identity/permissions.py).
  Project grants (`project_admin`, `editor`, `viewer`) add scoped permissions.
- Every non-public route declares a required permission; an undeclared route
  fails closed. API-key scopes (`read`, `write`, `ingest`, `admin`,
  `policy:activate`, `policy:evaluate`, `payload:reveal`) constrain keys, and
  human-only actions such as approval decisions and compliance attestations
  require a signed-in session.
- Tenant data is protected by forced row-level security and a non-superuser
  runtime role without `BYPASSRLS`; migrations and role grants live outside the
  runtime path.

## 3. Authentication and session security

- Passwords are stored with Argon2id. Sessions use opaque tokens stored hashed,
  with CSRF protection, idle and absolute expiry, rotation and revoke-all.
- MFA is TOTP with replay protection and one-time recovery codes. Organizations
  can require MFA for selected roles through `mfa_required_roles`
  (`PUT /v1/auth/mfa-policy`); a required user without MFA gets a restricted
  session that permits enrollment only.
- OIDC SSO supports authorization code + PKCE, state and nonce validation, RS256
  ID-token verification, allowed-domain enforcement and JIT group-to-role
  mapping that never grants `owner`.
- Login and API traffic are rate limited. Production requires secure cookies,
  HSTS at the proxy, an explicit CORS allowlist and configured session and API
  key secrets.

## 4. Privileged access and API keys

- `owner` and `admin` are privileged roles. Production organizations must set
  `mfa_required_roles` to include `owner` and `admin` before onboarding users.
- API keys are shown once, stored as peppered hashes, scoped to the minimum
  required capability, optionally project-bound and optionally expiring.
  Keys must be rotated on exposure or owner change and revoked when unused.
- Production operator access to the database, secrets and infrastructure is
  limited to named engineers, requires the provider's strongest available
  authentication, and is reviewed with other privileged access.
- The runtime database role used by the API and worker is `veritas_app`; schema
  owner/migration credentials are not used to serve traffic.

## 5. Joining, moving and leaving

- Access is requested by a manager, approved by an owner/admin and provisioned
  only for the required role. Access is removed within one business day of a
  role change or termination, or immediately for cause.
- Invitations expire and can be revoked; event history records invitation
  creation, revocation and acceptance.
- **Known product gap:** there is no in-product member role-change or removal
  endpoint at drafting time. Until it exists, membership and user-status changes
  are operator-assisted database changes performed under change control,
  recorded in the access-review evidence and tracked in the readiness checklist.

## 6. Access reviews

- Perform an access review at least quarterly and before a Type I observation
  date, and after any suspected compromise.
- Generate the evidence packet read-only:

  ```bash
  uv run python scripts/access_review.py --format md --output access-review.md
  uv run python scripts/access_review.py --format json --output access-review.json
  ```

- A reviewer with `owner` or `admin` responsibility examines members, roles,
  MFA status, API keys (scope, expiry, last use, revocation), sessions, SSO
  providers and pending invitations. Exceptions (for example missing MFA on a
  required role, privileged keys without expiry, stale keys, disabled users
  with memberships, SSO defaulting to admin, expired invitations) are
  dispositioned with an owner and due date.
- The review is attested in the compliance center (for C1.2 and CC6.1 support)
  and retained with the evidence register described in
  [Evidence collection](../compliance/EVIDENCE_COLLECTION.md).
- The tool reports exceptions; it does not change permissions and never selects
  password hashes, API-key hashes, session tokens or SSO client secrets.

## 7. Access logging and monitoring

- Authentication, session, MFA, API-key, membership, export, reveal, policy,
  compliance and data-subject actions emit `access.logged` events in the
  tamper-evident access stream and are readable through the audit log.
- Access logs exclude secrets and payload plaintext. Audit-of-auditors access
  is itself recorded.
- Alerts for unusual authentication or rate-limit activity are defined in the
  observability assets; production routing and on-call assignment are tracked
  as a launch gap.

## 8. Exceptions and review

- Exceptions are approved by management, time-bound and recorded.
- Breaches of this policy are handled under the
  [Incident Response Policy](./INCIDENT_RESPONSE_POLICY.md).
- Review and update this policy annually or after material identity changes.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
