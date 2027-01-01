# Releasing VeritasLayer

This runbook covers reproducible Community Edition source/package artifacts and
the checks required before a release candidate or final `v2.0.0` tag. Version
meanings and compatibility rules are in [VERSIONING.md](./VERSIONING.md).

The final GA tag and hosted deployment remain M5.9. M5.7 establishes the frozen
API contract, changelog, package versions, build artifacts and clean-install
evidence. Do not create or push the final `v2.0.0` tag until the M5.9 and M5.6
external gates are complete.

## 1. Pre-release checks

Run from a clean `master` checkout:

```bash
git status --short
git log -1 --oneline
export PATH="$HOME/.local/bin:$PATH"   # if uv/node are not already on PATH

make check
uv run python scripts/openapi.py --check
python3 scripts/check_docs_links.py
```

Also confirm:

- CI is green for the release commit in GitHub check runs.
- [CHANGELOG.md](../CHANGELOG.md) has the release notes and no placeholder remains.
- [docs/TRACKER.md](./TRACKER.md) and [docs/HANDOFF.md](./HANDOFF.md) have current evidence.
- No `.env`, key, real customer data, access-review packet with real addresses, or `dist/` artifact is staged.
- The external launch gates in the [SOC 2 readiness checklist](./compliance/SOC2_READINESS_CHECKLIST.md) are either complete or explicitly excluded from a non-GA release candidate.

## 2. Version bumps

For an API freeze/package release, verify the version map in
[VERSIONING.md §1](./VERSIONING.md#1-version-map). The M5.7 values are:

- Product/web/root: `2.0.0`.
- OpenAPI/API contract: `1.0.0` with URL major `/v1`.
- Python SDK: `1.0.0`.
- TypeScript SDK: `1.0.0`.
- Verifier: `1.0.0`.

After editing Python versions, run `uv lock` and commit `uv.lock`. After editing
the TypeScript version, run `npm install --package-lock-only --ignore-scripts`
in `packages/sdk-typescript` and commit `package-lock.json`.

## 3. Build release artifacts

Use an untracked output directory:

```bash
RELEASE_DIR="dist/release/2.0.0"
rm -rf "$RELEASE_DIR"
mkdir -p "$RELEASE_DIR"

# Python wheels and source distributions
uv build --package veritas-verify --out-dir "$RELEASE_DIR"
uv build --package veritaslayer-sdk --out-dir "$RELEASE_DIR"

# TypeScript SDK tarball
(
  cd packages/sdk-typescript
  npm ci
  npm run build
  npm pack --pack-destination "../../$RELEASE_DIR"
)

# Web static bundle (optional artifact; container image builds it too)
(
  cd apps/web
  npm ci
  npm run build
  tar -C dist -czf "../../$RELEASE_DIR/veritaslayer-web-2.0.0.tar.gz" .
)

# Clean source archive from the committed release commit
git archive --format=tar.gz --prefix=veritaslayer-2.0.0/ \
  -o "$RELEASE_DIR/veritaslayer-2.0.0-source.tar.gz" HEAD

(
  cd "$RELEASE_DIR"
  sha256sum ./* > SHA256SUMS
)

ls -lh "$RELEASE_DIR"
```

The `dist/` directory is git-ignored. Record the generated filenames and
SHA-256 values in the release verification notes; do not commit the binaries.

## 4. Verify packages in an isolated environment

Create a fresh virtual environment and install the built wheels:

```bash
TMP="$(mktemp -d /tmp/opencode/veritas-release.XXXXXX)"
python3.14 -m venv "$TMP/venv"
"$TMP/venv/bin/pip" install --upgrade pip
"$TMP/venv/bin/pip" install \
  "$RELEASE_DIR"/veritas_verify-1.0.0-*.whl \
  "$RELEASE_DIR"/veritaslayer_sdk-1.0.0-*.whl

"$TMP/venv/bin/veritas-verify" --help
"$TMP/venv/bin/python" - <<'PY'
import veritas_verify
import veritaslayer
assert veritas_verify.__version__ == "1.0.0"
assert veritaslayer.__version__ == "1.0.0"
print("package imports and versions OK")
PY
```

For the npm tarball, install it in a temporary Node project or inspect it with
`npm pack --dry-run`; the package must contain `dist/` and `README.md`.

## 5. Test the source archive and Community Edition install path

Extract the source archive outside the repository:

```bash
tar -xzf "$RELEASE_DIR/veritaslayer-2.0.0-source.tar.gz" -C "$TMP"
SRC="$TMP/veritaslayer-2.0.0"
cd "$SRC"

python3 scripts/check_docs_links.py
export PATH="$HOME/.local/bin:$PATH"
uv sync --all-packages
(cd apps/web && npm ci && npm run build)
```

Use a scratch PostgreSQL database. The local helper in the source archive can
start its own cluster with `make db`, but if a cluster is already using port
55432, create a scratch database in that server instead:

```bash
createdb -h 127.0.0.1 -p 55432 -U "$USER" veritas_release_check
export VERITAS_DATABASE_URL="postgresql://$USER@127.0.0.1:55432/veritas_release_check"
uv run python db/migrate.py
psql -h 127.0.0.1 -p 55432 -U "$USER" -d veritas_release_check -v ON_ERROR_STOP=1 -f scripts/db_roles.sql
```

Start the API with the runtime role and local-development-only secrets:

```bash
VERITAS_DB_ROLE=veritas_app \
VERITAS_ALLOW_LOCAL_KEYS=true \
VERITAS_SESSION_SECRET=release-check-session-secret-at-least-32-chars \
VERITAS_API_KEY_PEPPER=release-check-pepper-at-least-32-characters \
uv run uvicorn veritas_api.main:app --host 127.0.0.1 --port 18080
```

In another shell:

```bash
curl -fsS http://127.0.0.1:18080/healthz
curl -fsS http://127.0.0.1:18080/v1/version
```

Expected version fields: product `version` `2.0.0`, `api_version` `v1`,
`api_spec_version` `1.0.0`, and `event_spec_version` `vl:event:v1`.

Stop the API and drop the scratch database when finished. This source path
verifies the bare-metal/evaluation instructions in [SELF_HOST.md](./SELF_HOST.md).

## 6. Container and Helm artifacts

When Docker and Helm are available, verify the container release path:

```bash
docker build -f deploy/Dockerfile.api -t ghcr.io/crastatelvin/veritaslayer-api:2.0.0 .
docker build -f deploy/Dockerfile.web -t ghcr.io/crastatelvin/veritaslayer-web:2.0.0 .
docker compose -f deploy/compose.yaml config
helm template veritaslayer deploy/helm/veritaslayer >/tmp/opencode/helm-rendered.yaml
```

Push images only after the final release tag and credentials are available.

Image builds and the Compose stack were verified on 2027-01-01 on Docker 29.10.2
with the classic builder: `migrate`, `api`, `worker` and `web` built, `docker
compose up` reached a healthy API and console, `scripts/smoke.py` passed against
`http://127.0.0.1:8080`, and the worker drained scheduled jobs. Three packaging
defects were found and fixed by that run (missing `.dockerignore`, workspace
members installed before their sources were copied, and `postgres:18` rejecting
the legacy volume path). Buildx is absent in that environment, so the classic
builder is used; Helm rendering and Terraform plan/apply remain
release-environment checks, and the artifacts are covered structurally by
`apps/api/tests/test_deploy_artifacts.py`.

## 7. Tag and GitHub release

For a release candidate:

```bash
git tag -a v2.0.0-rc.1 -m "VeritasLayer v2.0.0-rc.1"
git push origin v2.0.0-rc.1
```

For the final release, M5.9 must be complete. Then tag `v2.0.0`, generate the
changelog section, attach `SHA256SUMS` and the approved source/package artifacts
(or link to published packages), and publish the GitHub release. Never move a
tag after it is pushed; cut `v2.0.1` or a new candidate instead.

## 8. Rollback

- Application rollback: redeploy the previous immutable image/chart revision.
- Database rollback: never restore an older database over a newer schema. Restore
  a verified backup into a new database, replay the key-destruction audit as
  described in [RUNBOOK.md](./RUNBOOK.md), verify chains, then switch.
- Package rollback: consumers pin the previous package version; yank a bad
  package only according to the registry's policy and publish a fixed version.