-- 0013_data_lifecycle.sql — retention, legal holds, DSAR and key-destruction audit.
--
-- Retention is resolved per event at ingest time and stored as a projection column
-- (ledger_events.retention_until), never in the canonical envelope. The expiry job
-- destroys the per-event encryption key and appends a retention.expired tombstone
-- to the affected stream; DSAR erasure does the same with data.erased tombstones.
--
-- key_destroyed_audit is an append-only record of every destroyed key. Restore
-- procedures replay it before serving traffic so a restored database backup cannot
-- resurrect a destroyed wrapped key (DESIGN §5.8).

ALTER TABLE ledger_events
    ADD COLUMN IF NOT EXISTS retention_until timestamptz;

CREATE INDEX IF NOT EXISTS ledger_events_expiry_idx
    ON ledger_events (org_id, retention_until)
    WHERE retention_until IS NOT NULL AND key_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS decisions_subject_idx
    ON decisions (org_id, subject_ref_hash)
    WHERE subject_ref_hash IS NOT NULL;

CREATE INDEX IF NOT EXISTS decisions_ledger_event_idx
    ON decisions (org_id, ledger_event_id)
    WHERE ledger_event_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- Retention policies
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS retention_policies (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
    agent_id uuid REFERENCES agents(id) ON DELETE CASCADE,
    data_class text NOT NULL DEFAULT 'default' CHECK (data_class <> ''),
    retention_days integer NOT NULL CHECK (retention_days > 0),
    legal_basis text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (agent_id IS NULL OR project_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS retention_policies_org_idx
    ON retention_policies (org_id, created_at DESC, id);
CREATE INDEX IF NOT EXISTS retention_policies_scope_idx
    ON retention_policies (org_id, project_id, agent_id, data_class);

-- ---------------------------------------------------------------------------
-- Legal holds
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS legal_holds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    scope jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(scope) = 'object'),
    reason text NOT NULL CHECK (reason <> ''),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    released_by uuid REFERENCES users(id) ON DELETE SET NULL,
    released_at timestamptz,
    CHECK (released_at IS NULL OR released_by IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS legal_holds_org_project_idx
    ON legal_holds (org_id, project_id, released_at);
CREATE INDEX IF NOT EXISTS legal_holds_org_created_idx
    ON legal_holds (org_id, created_at DESC, id);

-- ---------------------------------------------------------------------------
-- Data subjects and DSAR requests
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS data_subjects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    subject_ref_hash bytea NOT NULL CHECK (octet_length(subject_ref_hash) = 32),
    display_ref_enc bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, subject_ref_hash)
);

CREATE INDEX IF NOT EXISTS data_subjects_org_idx ON data_subjects (org_id);

CREATE TABLE IF NOT EXISTS dsar_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('access', 'erasure')),
    subject_id uuid NOT NULL REFERENCES data_subjects(id) ON DELETE RESTRICT,
    status text NOT NULL DEFAULT 'received' CHECK (status IN (
        'received', 'verifying', 'approved', 'rejected', 'executing',
        'completed', 'partially_completed'
    )),
    requested_by uuid REFERENCES users(id) ON DELETE SET NULL,
    approved_by uuid REFERENCES users(id) ON DELETE SET NULL,
    legal_basis text,
    result jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(result) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    approved_at timestamptz,
    rejected_at timestamptz,
    rejection_reason text,
    completed_at timestamptz,
    CHECK (approved_by IS NULL OR requested_by IS NULL OR approved_by <> requested_by),
    CHECK (rejected_at IS NULL OR status = 'rejected')
);

CREATE INDEX IF NOT EXISTS dsar_requests_org_created_idx
    ON dsar_requests (org_id, created_at DESC, id);
CREATE INDEX IF NOT EXISTS dsar_requests_org_status_idx
    ON dsar_requests (org_id, status);

-- ---------------------------------------------------------------------------
-- Append-only key-destruction audit (restore replay)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS key_destroyed_audit (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    key_id uuid NOT NULL REFERENCES encryption_keys(id) ON DELETE RESTRICT,
    event_id text,
    stream_id text,
    seq bigint,
    reason text NOT NULL CHECK (reason IN ('retention_expired', 'dsar_erasure')),
    destroyed_at timestamptz NOT NULL,
    tombstone_event_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, key_id)
);

CREATE INDEX IF NOT EXISTS key_destroyed_audit_org_idx
    ON key_destroyed_audit (org_id, destroyed_at DESC, id);

DROP TRIGGER IF EXISTS key_destroyed_audit_no_update_delete ON key_destroyed_audit;
CREATE TRIGGER key_destroyed_audit_no_update_delete
    BEFORE UPDATE OR DELETE ON key_destroyed_audit
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS key_destroyed_audit_no_truncate ON key_destroyed_audit;
CREATE TRIGGER key_destroyed_audit_no_truncate
    BEFORE TRUNCATE ON key_destroyed_audit
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------

ALTER TABLE retention_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE retention_policies FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS retention_policies_tenant_isolation ON retention_policies;
CREATE POLICY retention_policies_tenant_isolation ON retention_policies
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE legal_holds ENABLE ROW LEVEL SECURITY;
ALTER TABLE legal_holds FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS legal_holds_tenant_isolation ON legal_holds;
CREATE POLICY legal_holds_tenant_isolation ON legal_holds
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE data_subjects ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_subjects FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS data_subjects_tenant_isolation ON data_subjects;
CREATE POLICY data_subjects_tenant_isolation ON data_subjects
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE dsar_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE dsar_requests FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS dsar_requests_tenant_isolation ON dsar_requests;
CREATE POLICY dsar_requests_tenant_isolation ON dsar_requests
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE key_destroyed_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE key_destroyed_audit FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS key_destroyed_audit_tenant_isolation ON key_destroyed_audit;
CREATE POLICY key_destroyed_audit_tenant_isolation ON key_destroyed_audit
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

-- ---------------------------------------------------------------------------
-- Cross-tenant expiry discovery (same narrow pattern as vl_checkpoint_candidates)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION vl_retention_orgs(p_limit integer DEFAULT 100)
RETURNS TABLE (org_id uuid)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT DISTINCT e.org_id
    FROM public.ledger_events e
    JOIN public.encryption_keys k ON k.id = e.key_id
    WHERE e.retention_until IS NOT NULL
      AND e.retention_until <= now()
      AND k.status = 'active'
    ORDER BY e.org_id
    LIMIT p_limit
$$;

REVOKE ALL ON FUNCTION vl_retention_orgs(integer) FROM PUBLIC;
