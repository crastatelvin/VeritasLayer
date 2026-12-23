# Bug bounty brief (draft)

Status: **brief drafted; program not launched.** A hosted bounty platform and
budget are external steps tracked in [`docs/TRACKER.md`](../TRACKER.md)
(M4.10 / M5.6).

## Program shape

- Private, invite-only before GA; public after GA.
- Rewards by severity, paid in USD; duplicates are decided by first report time.
- Safe harbor per [`SECURITY.md`](../../SECURITY.md).

## Severity and reward bands (draft)

| Severity | Examples | Suggested range |
|---|---|---|
| Critical | Cross-tenant read/write; forging valid ledger evidence; offline verifier bypass; RCE; auth bypass to Owner | $3,000-$10,000 |
| High | Privilege escalation across roles; key or payload disclosure; SSRF to metadata; stored XSS in the console | $1,000-$3,000 |
| Medium | CSRF on a sensitive route; limited information disclosure; rate-limit bypass with impact | $250-$1,000 |
| Low | Missing hardening headers, verbose errors without secrets, minor open redirect | Recognition / swag |

Final amounts depend on exploitability, impact and report quality. The scale is
a placeholder until the program is funded.

## Out of scope

- Localhost development servers and test credentials committed in tests
  (clearly fake values).
- Findings requiring a compromised device, physical access or a malicious browser
  extension.
- Best-practice reports without a security impact (e.g. missing HSTS on HTTP).
- Vulnerabilities in third-party dependencies (report upstream; we triage
  impact separately).
- DoS by volume.

## Triage process

1. Report received (ack within 2 business days).
2. Reproduction on the current release; severity assigned.
3. Fix, release, retest, reward and coordinated disclosure.
