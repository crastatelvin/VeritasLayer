-- 0016_usage.sql — monthly usage meters for plan limits.
--
-- One row per organization, period (UTC month) and metric (events ingested,
-- explanations generated, stored ciphertext bytes). Ingest updates the meters in
-- the same transaction as the ledger write; seats are counted from memberships at
-- read time. Tenant table: RLS enabled and forced with USING + WITH CHECK.

CREATE TABLE IF NOT EXISTS usage_meters (
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    period_start timestamptz NOT NULL,
    metric text NOT NULL CHECK (metric <> ''),
    quantity bigint NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, period_start, metric)
);

ALTER TABLE usage_meters ENABLE ROW LEVEL SECURITY;
ALTER TABLE usage_meters FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS usage_meters_tenant_isolation ON usage_meters;
CREATE POLICY usage_meters_tenant_isolation ON usage_meters
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
