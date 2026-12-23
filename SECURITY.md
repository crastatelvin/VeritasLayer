# Security policy

VeritasLayer records AI decisions in a hash-chained, signed ledger and proves
them offline. We take reports about the confidentiality, integrity,
availability or authenticity of that evidence seriously.

## Supported versions

| Version | Supported |
|---|---|
| 2.x (current) | Yes |
| Legacy v1 | No - removed from this repository |

## Reporting a vulnerability

**Do not open a public issue for a security problem.**

Email **security@veritaslayer.dev** (or use the contact in
[`security.txt`](apps/web/public/.well-known/security.txt)). If you need
end-to-end encryption, say so and we will exchange a key before you send
details.

Please include:

- the affected component (API, verifier, SDK, web console, deployment),
- a description and impact assessment,
- reproduction steps or a proof of concept,
- the version/commit and your environment,
- whether you have already disclosed it elsewhere.

## What we do

| Stage | Target |
|---|---|
| Acknowledge | 2 business days |
| Triage and severity | 5 business days |
| Fix plan for critical/high | 30 days |
| Default disclosure deadline | 90 days after report (coordinated) |

We will keep you informed, credit you if you want (or stay anonymous), and
coordinate disclosure. We do not pursue legal action against researchers who
follow this policy, test only against their own accounts and data, avoid
privacy violations, service disruption and destructive testing, and give us a
reasonable time to fix before publishing.

## Scope

In scope: the v2 API, the offline verifier (`veritas-verify`), the Python and
TypeScript SDKs, the web console, and the deployment artifacts in this
repository.

Out of scope: local development servers bound to `127.0.0.1`, findings that
require a compromised host or physical access, social engineering, spam, and
volumetric denial of service without a meaningful amplification. Vulnerabilities
in third-party dependencies should be reported upstream (we still want to know
if VeritasLayer is affected).

## More detail

- [`docs/security/THREAT_MODEL.md`](docs/security/THREAT_MODEL.md) - assets,
  trust boundaries, STRIDE analysis, residual risks.
- [`docs/security/PENTEST_SCOPE.md`](docs/security/PENTEST_SCOPE.md) - scope for
  the external penetration test.
- [`docs/security/BUG_BOUNTY.md`](docs/security/BUG_BOUNTY.md) - bounty brief
  and severity criteria.
