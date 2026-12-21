-- 0005_exports.sql — export jobs, verifiable bundle artifacts and download audit.
--
-- An export is built from ledger events into the bundle format verified by
-- veritas-verify (DESIGN §5.7). The row tracks the lifecycle
-- queued -> building -> ready | failed | expired; object_ref and manifest_hash are
-- only set for ready exports (a failed build is never marked ready).

CREATE TABLE IF NOT EXISTS evidence_exports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    kind text NOT NULL CHECK (kind IN ('evidence_bundle', 'proof_bundle', 'audit_packet')),
    params jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'building', 'ready', 'failed', 'expired')),
    object_ref text,
    manifest_hash bytea CHECK (manifest_hash IS NULL OR octet_length(manifest_hash) = 32),
    error text,
    requested_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    expires_at timestamptz,
    CHECK ((status = 'ready') = (object_ref IS NOT NULL)),
    CHECK ((status = 'ready') = (manifest_hash IS NOT NULL)),
    CHECK ((status IN ('ready', 'failed', 'expired')) = (completed_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS evidence_exports_org_created_idx
    ON evidence_exports (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS evidence_exports_status_idx ON evidence_exports (status);

ALTER TABLE evidence_exports ENABLE ROW LEVEL SECURITY;
ALTER TABLE evidence_exports FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS evidence_exports_tenant_isolation ON evidence_exports;
CREATE POLICY evidence_exports_tenant_isolation ON evidence_exports
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
