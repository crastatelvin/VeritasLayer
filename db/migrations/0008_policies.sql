-- 0008_policies.sql — policy registry, immutable versions and evaluation history.
--
-- Policy identity is the authoring slug from the policy spec (for example
-- ``high_value_refund_requires_approval``), unique per organization. Versions
-- move draft -> active -> retired: activation creates no in-place edits, and a
-- trigger rejects every mutation except draft->active and active->retired, so
-- an activated version can never be edited or deleted. At most one version of a
-- policy is active at any time. Evaluations are an append-only audit projection;
-- the authoritative record is the ``policy.evaluated`` governance ledger event.

CREATE TABLE IF NOT EXISTS policies (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9_]{2,63}$'),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (name <> ''),
    current_version integer NOT NULL DEFAULT 0 CHECK (current_version >= 0),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id)
);

CREATE INDEX IF NOT EXISTS policies_org_created_idx
    ON policies (org_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS policies_org_project_idx ON policies (org_id, project_id);

CREATE TABLE IF NOT EXISTS policy_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    policy_id text NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    spec jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object'),
    compiled_ast jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(compiled_ast) = 'object'),
    status text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'retired')),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    activated_by uuid REFERENCES users(id) ON DELETE SET NULL,
    activated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, policy_id) REFERENCES policies (org_id, id) ON DELETE CASCADE,
    UNIQUE (org_id, policy_id, version),
    CHECK ((status = 'draft') = (activated_at IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS policy_versions_one_active_idx
    ON policy_versions (org_id, policy_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS policy_versions_org_status_idx
    ON policy_versions (org_id, status) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS policy_evaluations (
    id text PRIMARY KEY CHECK (id ~ '^pev_'),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    decision_id text,
    policy_version_id uuid REFERENCES policy_versions(id) ON DELETE RESTRICT,
    action text NOT NULL
        CHECK (action IN ('allow', 'deny', 'require_approval', 'redact')),
    result jsonb NOT NULL,
    latency_ms double precision NOT NULL CHECK (latency_ms >= 0),
    ledger_event_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS policy_evaluations_org_created_idx
    ON policy_evaluations (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS policy_evaluations_org_decision_idx
    ON policy_evaluations (org_id, decision_id) WHERE decision_id IS NOT NULL;

ALTER TABLE policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE policies FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS policies_tenant_isolation ON policies;
CREATE POLICY policies_tenant_isolation ON policies
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE policy_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_versions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS policy_versions_tenant_isolation ON policy_versions;
CREATE POLICY policy_versions_tenant_isolation ON policy_versions
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE policy_evaluations ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_evaluations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS policy_evaluations_tenant_isolation ON policy_evaluations;
CREATE POLICY policy_evaluations_tenant_isolation ON policy_evaluations
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

-- ---------------------------------------------------------------------------
-- Immutability guards
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION vl_guard_policy_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'policies cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.org_id IS DISTINCT FROM OLD.org_id
        OR NEW.id IS DISTINCT FROM OLD.id
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.current_version < OLD.current_version THEN
        RAISE EXCEPTION 'policy identity and history are immutable'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS policies_guard_mutation ON policies;
CREATE TRIGGER policies_guard_mutation
    BEFORE UPDATE OR DELETE ON policies
    FOR EACH ROW EXECUTE FUNCTION vl_guard_policy_mutation();

CREATE OR REPLACE FUNCTION vl_guard_policy_version_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'policy versions cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.org_id IS DISTINCT FROM OLD.org_id
        OR NEW.id IS DISTINCT FROM OLD.id
        OR NEW.policy_id IS DISTINCT FROM OLD.policy_id
        OR NEW.version IS DISTINCT FROM OLD.version
        OR NEW.spec IS DISTINCT FROM OLD.spec
        OR NEW.compiled_ast IS DISTINCT FROM OLD.compiled_ast
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'policy version % content is immutable', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.status = 'draft' AND NEW.status = 'active' AND NEW.activated_at IS NOT NULL THEN
        RETURN NEW;
    END IF;
    IF OLD.status = 'active' AND NEW.status = 'retired'
        AND NEW.activated_by IS NOT DISTINCT FROM OLD.activated_by
        AND NEW.activated_at IS NOT DISTINCT FROM OLD.activated_at THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'policy version % cannot transition % -> %', OLD.id, OLD.status, NEW.status
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

DROP TRIGGER IF EXISTS policy_versions_guard_mutation ON policy_versions;
CREATE TRIGGER policy_versions_guard_mutation
    BEFORE UPDATE OR DELETE ON policy_versions
    FOR EACH ROW EXECUTE FUNCTION vl_guard_policy_version_mutation();

DROP TRIGGER IF EXISTS policy_versions_no_truncate ON policy_versions;
CREATE TRIGGER policy_versions_no_truncate
    BEFORE TRUNCATE ON policy_versions
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS policies_no_truncate ON policies;
CREATE TRIGGER policies_no_truncate
    BEFORE TRUNCATE ON policies
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS policy_evaluations_no_update_delete ON policy_evaluations;
CREATE TRIGGER policy_evaluations_no_update_delete
    BEFORE UPDATE OR DELETE ON policy_evaluations
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS policy_evaluations_no_truncate ON policy_evaluations;
CREATE TRIGGER policy_evaluations_no_truncate
    BEFORE TRUNCATE ON policy_evaluations
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();
