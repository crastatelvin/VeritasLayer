-- 0011_incidents.sql — incident register, timeline and linked decisions.
--
-- An incident is a governance record for an AI failure or near miss. Every
-- mutation is appended to incident_events and mirrored into the governance
-- ledger stream by the API. Regulatory deadlines are planning aids computed
-- from the awareness time and an explicit EU AI Act Art. 73 clock; they are
-- never presented as legal advice.

CREATE TABLE IF NOT EXISTS incidents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    title text NOT NULL CHECK (title <> ''),
    description text,
    severity text NOT NULL DEFAULT 'medium'
        CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'investigating', 'mitigated', 'reported', 'closed')),
    reportable boolean NOT NULL DEFAULT false,
    clock_kind text NOT NULL DEFAULT 'general'
        CHECK (clock_kind IN ('none', 'general', 'death', 'widespread')),
    awareness_at timestamptz,
    deadline_at timestamptz,
    owner_id uuid REFERENCES users(id) ON DELETE SET NULL,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS incidents_org_created_idx ON incidents (org_id, created_at DESC, id);
CREATE INDEX IF NOT EXISTS incidents_org_status_idx ON incidents (org_id, status);

CREATE TABLE IF NOT EXISTS incident_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    seq bigint GENERATED ALWAYS AS IDENTITY,
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    incident_id uuid NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (
        kind IN (
            'created', 'status_changed', 'severity_changed', 'clock_changed',
            'owner_changed', 'reportable_changed', 'updated', 'comment',
            'decision_linked', 'decision_unlinked', 'exported'
        )
    ),
    actor_type text NOT NULL CHECK (actor_type IN ('user', 'system', 'api_key')),
    actor_id text,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(payload) = 'object'),
    ledger_event_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS incident_events_org_incident_idx
    ON incident_events (org_id, incident_id, created_at, id);

CREATE TABLE IF NOT EXISTS incident_links (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    incident_id uuid NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    decision_id text NOT NULL,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, decision_id) REFERENCES decisions (org_id, decision_id)
        ON DELETE CASCADE,
    UNIQUE (org_id, incident_id, decision_id)
);

CREATE INDEX IF NOT EXISTS incident_links_org_decision_idx
    ON incident_links (org_id, decision_id);

ALTER TABLE incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE incidents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS incidents_tenant_isolation ON incidents;
CREATE POLICY incidents_tenant_isolation ON incidents
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE incident_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS incident_events_tenant_isolation ON incident_events;
CREATE POLICY incident_events_tenant_isolation ON incident_events
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE incident_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_links FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS incident_links_tenant_isolation ON incident_links;
CREATE POLICY incident_links_tenant_isolation ON incident_links
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

-- Timeline events are append-only.
DROP TRIGGER IF EXISTS incident_events_no_update_delete ON incident_events;
CREATE TRIGGER incident_events_no_update_delete
    BEFORE UPDATE OR DELETE ON incident_events
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS incident_events_no_truncate ON incident_events;
CREATE TRIGGER incident_events_no_truncate
    BEFORE TRUNCATE ON incident_events
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();
