-- 0006_explanations.sql — versioned, derived explanation artifacts.
--
-- Explanations are derived from ledger projections and are never authoritative:
-- every row cites evidence-pack IDs, records its generation mode and verification,
-- and is superseded (never mutated) on regeneration. Exactly one row per decision
-- can be current. The prose is not stored in the ledger; an explanation.generated
-- governance event records the artifact hash.

CREATE TABLE IF NOT EXISTS explanations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    decision_id text NOT NULL,
    evidence_pack_hash bytea NOT NULL CHECK (octet_length(evidence_pack_hash) = 32),
    provider text NOT NULL,
    model text NOT NULL,
    prompt_version text NOT NULL,
    schema_version text NOT NULL,
    generation_mode text NOT NULL
        CHECK (generation_mode IN ('template', 'llm_structural', 'llm_verified', 'abstained')),
    output jsonb NOT NULL,
    verification jsonb NOT NULL,
    artifact_hash bytea NOT NULL CHECK (octet_length(artifact_hash) = 32),
    status text NOT NULL DEFAULT 'current' CHECK (status IN ('current', 'superseded')),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, decision_id) REFERENCES decisions (org_id, decision_id)
        ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS explanations_one_current_idx
    ON explanations (org_id, decision_id) WHERE status = 'current';
CREATE INDEX IF NOT EXISTS explanations_org_decision_created_idx
    ON explanations (org_id, decision_id, created_at DESC);

ALTER TABLE explanations ENABLE ROW LEVEL SECURITY;
ALTER TABLE explanations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS explanations_tenant_isolation ON explanations;
CREATE POLICY explanations_tenant_isolation ON explanations
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
