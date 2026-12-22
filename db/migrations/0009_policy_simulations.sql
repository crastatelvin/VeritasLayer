-- 0009_policy_simulations.sql — bounded dry-runs of draft policy versions.
--
-- A simulation evaluates a policy version against historical decisions (or one
-- ad-hoc context) and stores the action distribution, changed decisions and
-- samples. Simulations never write ledger events: they are a mutable job record
-- (queued -> running -> completed | failed) used by the Policy Studio safety gate.

CREATE TABLE IF NOT EXISTS policy_simulations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    policy_id text NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    request jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(request) = 'object'),
    result jsonb CHECK (result IS NULL OR jsonb_typeof(result) = 'object'),
    error text,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    FOREIGN KEY (org_id, policy_id) REFERENCES policies (org_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS policy_simulations_org_policy_created_idx
    ON policy_simulations (org_id, policy_id, created_at DESC);

ALTER TABLE policy_simulations ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_simulations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS policy_simulations_tenant_isolation ON policy_simulations;
CREATE POLICY policy_simulations_tenant_isolation ON policy_simulations
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
