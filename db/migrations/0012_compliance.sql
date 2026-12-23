-- 0012_compliance.sql — compliance framework catalog and per-org control evidence.
--
-- Frameworks and controls are a global catalog seeded from versioned YAML files
-- shipped with the API (compliance/frameworks/*.yaml). control_evidence stores
-- the latest computed assessment and manual attestation for one organization,
-- control and reporting period. Attestations are signed by the organization key
-- and mirrored into the governance ledger stream by the API; the catalog and
-- evidence never claim legal compliance, only observed evidence.

CREATE TABLE IF NOT EXISTS compliance_frameworks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key text NOT NULL UNIQUE CHECK (key <> ''),
    name text NOT NULL CHECK (name <> ''),
    version text NOT NULL,
    authority text NOT NULL,
    source_url text,
    description text NOT NULL DEFAULT '',
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS compliance_controls (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    framework_id uuid NOT NULL REFERENCES compliance_frameworks(id) ON DELETE CASCADE,
    ref text NOT NULL CHECK (ref <> ''),
    title text NOT NULL CHECK (title <> ''),
    description text NOT NULL DEFAULT '',
    automation_key text,
    evidence_expectations jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(evidence_expectations) = 'array'),
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (framework_id, ref)
);

CREATE INDEX IF NOT EXISTS compliance_controls_framework_idx
    ON compliance_controls (framework_id, sort_order, ref);

CREATE TABLE IF NOT EXISTS control_evidence (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    control_id uuid NOT NULL REFERENCES compliance_controls(id) ON DELETE CASCADE,
    period_start timestamptz NOT NULL,
    period_end timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'gap' CHECK (status IN ('met', 'partial', 'gap')),
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(evidence) = 'object'),
    computed_at timestamptz NOT NULL DEFAULT now(),
    attestation jsonb CHECK (attestation IS NULL OR jsonb_typeof(attestation) = 'object'),
    owner_id uuid REFERENCES users(id) ON DELETE SET NULL,
    expires_at timestamptz,
    attested_by uuid REFERENCES users(id) ON DELETE SET NULL,
    attested_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (period_end > period_start),
    UNIQUE (org_id, control_id, period_start, period_end)
);

CREATE INDEX IF NOT EXISTS control_evidence_org_control_idx
    ON control_evidence (org_id, control_id, period_start DESC, period_end DESC);
CREATE INDEX IF NOT EXISTS control_evidence_org_attested_idx
    ON control_evidence (org_id, expires_at DESC)
    WHERE attestation IS NOT NULL;

ALTER TABLE control_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE control_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS control_evidence_tenant_isolation ON control_evidence;
CREATE POLICY control_evidence_tenant_isolation ON control_evidence
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
