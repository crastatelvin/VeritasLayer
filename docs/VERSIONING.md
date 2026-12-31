// @input: versioning_doc <<'VL_DOC_END'
# Versioning, API freeze and deprecation policy

**Status:** applies to the VeritasLayer v2.0.0 release line from the M5.7 API
freeze. The product `v2.0.0` Git tag is created at M5.9 after the GA gates; the
API and package versions below describe the release-candidate contract.

This policy is part of the M5.7 release deliverable. It does not claim that the
hosted service is generally available, certified or externally pentested; see
the [tracker](./TRACKER.md) and [SOC 2 readiness checklist](./compliance/SOC2_READINESS_CHECKLIST.md)
for open launch gates.

## 1. Version map

VeritasLayer versions several related artifacts independently. Do not infer the
API version from the product tag or vice versa.

| Artifact | Version at M5.7 | Source of truth | Meaning |
|---|---:|---|---|
| Product, API service, web console, root workspace | `2.0.0` | `apps/api/veritas_api/__init__.py`, `apps/web/package.json`, root `pyproject.toml` | The v2 rebuild release train and Git tag `v2.0.0-rc.N` / `v2.0.0` |
| HTTP API contract | major `v1` in the URL; OpenAPI `info.version` `1.0.0` | `apps/api/veritas_api/api_versioning.py`, [`docs/openapi.json`](./openapi.json) | The public REST contract; `/v1/version` reports both product and API versions |
| Python SDK (`veritaslayer-sdk`) | `1.0.0` | `packages/sdk-python/pyproject.toml`, `veritaslayer/__init__.py` | Stable SDK contract for the `/v1` API |
| TypeScript SDK (`@veritaslayer/sdk`) | `1.0.0` | `packages/sdk-typescript/package.json` | Stable SDK contract for the `/v1` API; the earlier `2.0.0-alpha.0` string was an internal development label |
| Offline verifier (`veritas-verify`) | `1.0.0` | `packages/verifier/pyproject.toml`, `veritas_verify/__init__.py` | Stable CLI/library release for evidence bundles |
| Event hash format | `vl:event:v1` | `packages/verifier/veritas_verify/events.py` | Canonical event body/hash/chain format |
| Bundle format | `bundle_version = "1"` | `packages/verifier/veritas_verify/bundle.py` | Evidence bundle manifest/layout |
| Database schema | sequential migrations | `db/migrations/` | Forward-only, idempotent migrations; no separate schema semver |
| Compliance framework packs | per-pack `version` | `apps/api/veritas_api/compliance/frameworks/*.yaml` | Content versions for control catalogs |

The product is called VeritasLayer v2 because this repository is the second
generation of the product. Its public HTTP API is nevertheless `/v1`: the first
stable external API contract. SDK and verifier packages start at `1.0.0`
because no stable package release had been published before this freeze.

## 2. Semantic versioning

Published packages and the OpenAPI contract follow [Semantic Versioning 2.0.0](https://semver.org/):

- **MAJOR** versions contain incompatible API, package or bundle-format changes.
- **MINOR** versions add functionality in a backward-compatible manner.
- **PATCH** versions contain backward-compatible fixes, documentation and
  internal implementation changes.
- Pre-release candidates use `-rc.N` (for example `2.0.0-rc.1` for the product
  or `1.0.0-rc.1` for a package if a candidate is needed).

The product tag remains `v2.0.0` because the application release train is v2.
Package tags, if packages are released from this repository without a product
release, use the package name prefix, for example
`veritas-verify-v1.0.0` or `sdk-typescript-v1.0.0`. The exact publishing
workflow is in [Releasing VeritasLayer](./RELEASING.md).

## 3. Compatibility within `/v1`

The following are compatible changes and may ship in `/v1`:

- New endpoints and new HTTP methods on existing resources.
- New optional request fields, query parameters, headers and webhook event
  types. Clients must ignore unknown response fields and event types.
- New response fields and additive enum values where clients follow the
  extensibility rules below.
- New framework packs, compliance controls, metrics and log fields that do not
  alter existing response semantics.
- Performance, security and internal implementation changes with unchanged
  wire behavior.
- New optional API-key scopes that are not required by existing endpoints.

The following are breaking changes and must not be made silently in `/v1`:

- Removing or renaming an endpoint, request field, response field, enum value,
  error code or webhook event.
- Changing a field's type, format, units, nullability or semantic meaning.
- Adding a required request field or tightening validation so previously valid
  requests fail.
- Changing authentication, authorization scope, tenant-isolation, pagination,
  idempotency or rate-limit semantics in a way that breaks existing clients.
- Changing stable error `code` values or the meaning of status codes.
- Changing canonical JSON, event hashing, chain rules, checkpoint signatures,
  bundle layout or proof verification in a way that invalidates existing
  evidence. Those changes require a new event/bundle spec version and verifier
  support.
- Changing database migrations destructively without the expand/contract
  procedure and a tested migration path.

Adding a response enum value is additive for readers, but strict clients that
exhaustively switch over enums should treat unknown values as an extension case.
Adding a request enum value is compatible for servers but may require older
clients to upgrade before using it.

## 4. Freeze rules

From the M5.7 freeze until the `/v2` API is introduced:

1. The committed [`docs/openapi.json`](./openapi.json) is the API contract.
   Run `make openapi` after API changes and `uv run python scripts/openapi.py --check`
   before commit; CI enforces the snapshot.
2. Business HTTP endpoints belong under `/v1`. The only unversioned HTTP
   endpoints are platform endpoints: `/healthz`, `/readyz`, `/metrics`,
   `/openapi.json` and `/docs`.
3. Changes to the API must update tests, the OpenAPI snapshot,
   [`docs/API.md`](./API.md) when usage changes, and the
   [CHANGELOG](../CHANGELOG.md).
4. Database changes use forward-only numbered migrations and expand/contract
   ordering: add compatible structures first, deploy code that handles both,
   then contract in a later release.
5. Event and bundle format changes require a new spec identifier, verifier
   support, migration/reading of old formats and tamper/verification tests.
6. A breaking API change requires a new URL major (`/v2`), a migration guide,
   parallel support for the previous major during the deprecation window, and
   updated SDK major versions.

## 5. Deprecation policy

When an endpoint, field, package API or behavior is deprecated:

1. Record it in the [CHANGELOG](../CHANGELOG.md) and the relevant API or package
   documentation, including the replacement and planned removal version.
2. Add the standard deprecation headers to affected HTTP responses where
   practical:
   - `Deprecation: <HTTP-date>` or `Deprecation: true`;
   - `Sunset: <HTTP-date>` when a removal date is known;
   - `Link: <https://docs.veritaslayer.dev/...>; rel="deprecation"` or a
     repository documentation link when the public docs site is not yet live.
3. Keep deprecated behavior tested during the deprecation window. Do not remove
   it in a minor or patch release.
4. For self-hosted users, target at least one minor release and 90 days of
   notice before removal. A shorter window is allowed for a security or legal
   emergency; the reason must be recorded in the changelog and incident record.
5. Removal of a deprecated `/v1` capability happens only with a new API major
   version unless the capability was never usable in a stable release.
6. SDK deprecations use language-native markers (`DeprecationWarning` in Python,
   `@deprecated` JSDoc in TypeScript) with the replacement and minimum removal
   version.

There are no deprecated stable endpoints at the M5.7 freeze. Internal alpha
interfaces that were never published are not treated as stable deprecations;
their history is recorded in [HANDOFF.md](./HANDOFF.md).

## 6. Release and version-bump checklist

See [Releasing VeritasLayer](./RELEASING.md) for the full build and verification
procedure. At minimum, a release updates:

- `apps/api/veritas_api/__init__.py` and `apps/web/package.json` for the product;
- `apps/api/veritas_api/api_versioning.py` when the API spec version changes;
- `packages/sdk-python/pyproject.toml` and `veritaslayer/__init__.py`;
- `packages/sdk-typescript/package.json` and `package-lock.json`;
- `packages/verifier/pyproject.toml` and `veritas_verify/__init__.py`;
- `uv.lock` after Python version changes;
- [`docs/openapi.json`](./openapi.json), the [CHANGELOG](../CHANGELOG.md) and
  [HANDOFF.md](./HANDOFF.md).

Never overwrite or move an existing release tag. If a release artifact is wrong,
cut a new patch or release candidate.
VL_DOC_END