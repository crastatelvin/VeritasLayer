-- 0002_ledger.sql — verifiable ledger, keys, checkpoints, anchors and projections.
--
-- Append-only evidence tables (ledger_events, ledger_idempotency, ledger_checkpoints,
-- ledger_anchors) are protected by BEFORE UPDATE/DELETE/TRUNCATE triggers and by the
-- runtime role having INSERT/SELECT grants only (scripts/db_roles.sql). The migration
-- role/owner is still subject to the triggers; the offline verifier is the backstop
-- against an owner who disables them.
--
-- encryption_keys is the one mutable table: the shredder may only destroy a key
-- (wrapped_key -> NULL, status = 'destroyed'); a trigger rejects every other change.
--
-- All tenant tables have RLS enabled AND forced; policies check app.org_id for both
-- USING and WITH CHECK, matching 0001_identity.sql.
--
-- Partitioning note: DESIGN §4.2 says ledger_events is partitioned by occurred_at at
-- scale. A partitioned table requires the partition key in the primary key, which the
-- designed PK (org_id, stream_id, seq) does not include. This is deferred until measured
-- volume requires it (M4.8/M6.3) and must be decided with an ADR before changing the PK.

-- ---------------------------------------------------------------------------
-- Signing keys and encryption keys
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS signing_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    algorithm text NOT NULL CHECK (algorithm IN ('ed25519', 'ecdsa-p256-sha256')),
    public_key bytea NOT NULL CHECK (octet_length(public_key) > 0),
    fingerprint text NOT NULL UNIQUE CHECK (fingerprint ~ '^sha256:[0-9a-f]{64}$'),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired', 'revoked')),
    valid_from timestamptz,
    valid_until timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    retired_at timestamptz,
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);

CREATE INDEX IF NOT EXISTS signing_keys_org_id_idx ON signing_keys (org_id);
CREATE INDEX IF NOT EXISTS signing_keys_org_status_idx ON signing_keys (org_id, status);

CREATE TABLE IF NOT EXISTS encryption_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    kind text NOT NULL CHECK (kind IN ('tenant', 'event')),
    algorithm text NOT NULL DEFAULT 'aes-256-gcm' CHECK (algorithm IN ('aes-256-gcm')),
    wrapped_key bytea,
    kek_id text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'destroyed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    destroyed_at timestamptz,
    destroy_reason text,
    CHECK ((status = 'destroyed') = (wrapped_key IS NULL)),
    CHECK ((status = 'destroyed') = (destroyed_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS encryption_keys_org_id_idx ON encryption_keys (org_id);
CREATE INDEX IF NOT EXISTS encryption_keys_org_kind_status_idx
    ON encryption_keys (org_id, kind, status);

-- ---------------------------------------------------------------------------
-- Append-only ledger
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ledger_events (
    global_seq bigint GENERATED ALWAYS AS IDENTITY,
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    stream_id text NOT NULL CHECK (stream_id <> ''),
    seq bigint NOT NULL CHECK (seq >= 1),
    event_id text NOT NULL CHECK (event_id ~ '^evt_'),
    event_type text NOT NULL CHECK (event_type <> ''),
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    trace_id text,
    span_id text,
    idempotency_key text,
    prev_hash bytea NOT NULL CHECK (octet_length(prev_hash) = 32),
    event_hash bytea NOT NULL CHECK (octet_length(event_hash) = 32),
    payload_ref text,
    plaintext_hash bytea CHECK (plaintext_hash IS NULL OR octet_length(plaintext_hash) = 32),
    ciphertext_hash bytea CHECK (ciphertext_hash IS NULL OR octet_length(ciphertext_hash) = 32),
    key_id uuid REFERENCES encryption_keys(id) ON DELETE RESTRICT,
    envelope jsonb NOT NULL,
    actor jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, stream_id, seq),
    UNIQUE (org_id, event_id),
    UNIQUE (org_id, global_seq),
    CHECK (prev_hash <> event_hash)
);

CREATE INDEX IF NOT EXISTS ledger_events_org_occurred_idx
    ON ledger_events (org_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ledger_events_org_project_occurred_idx
    ON ledger_events (org_id, project_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ledger_events_org_type_idx
    ON ledger_events (org_id, event_type);
CREATE INDEX IF NOT EXISTS ledger_events_org_trace_idx
    ON ledger_events (org_id, trace_id) WHERE trace_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ledger_idempotency (
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    idempotency_key text NOT NULL CHECK (idempotency_key <> ''),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS ledger_idempotency_created_idx ON ledger_idempotency (created_at);

CREATE TABLE IF NOT EXISTS ledger_checkpoints (
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    stream_id text NOT NULL CHECK (stream_id <> ''),
    to_seq bigint NOT NULL CHECK (to_seq >= 0),
    from_seq bigint NOT NULL CHECK (from_seq >= 0),
    event_count bigint NOT NULL CHECK (event_count >= 0),
    merkle_root bytea NOT NULL CHECK (octet_length(merkle_root) = 32),
    head_event_hash bytea NOT NULL CHECK (octet_length(head_event_hash) = 32),
    prev_checkpoint_hash bytea NOT NULL CHECK (octet_length(prev_checkpoint_hash) = 32),
    checkpoint_hash bytea NOT NULL CHECK (octet_length(checkpoint_hash) = 32),
    signing_key_id uuid NOT NULL REFERENCES signing_keys(id) ON DELETE RESTRICT,
    algorithm text NOT NULL CHECK (algorithm IN ('ed25519', 'ecdsa-p256-sha256')),
    signature bytea NOT NULL CHECK (octet_length(signature) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, stream_id, to_seq),
    UNIQUE (org_id, checkpoint_hash),
    CHECK (from_seq <= to_seq),
    CHECK (to_seq - from_seq = event_count)
);

CREATE TABLE IF NOT EXISTS ledger_anchors (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
    checkpoint_hash bytea NOT NULL CHECK (octet_length(checkpoint_hash) = 32),
    kind text NOT NULL CHECK (kind IN ('rfc3161', 'rekor')),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ledger_anchors_org_checkpoint_idx
    ON ledger_anchors (org_id, checkpoint_hash);

-- ---------------------------------------------------------------------------
-- Capture projections (rebuildable from the ledger)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS agents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (name <> ''),
    version text NOT NULL CHECK (version <> ''),
    framework text,
    owner text,
    risk_class text NOT NULL DEFAULT 'standard'
        CHECK (risk_class IN ('minimal', 'limited', 'high', 'unacceptable', 'standard')),
    capture_policy jsonb NOT NULL DEFAULT '{}'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, project_id, name, version)
);

CREATE INDEX IF NOT EXISTS agents_org_id_idx ON agents (org_id);

CREATE TABLE IF NOT EXISTS traces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    agent_id uuid REFERENCES agents(id) ON DELETE SET NULL,
    trace_id text NOT NULL CHECK (trace_id <> ''),
    name text,
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'error')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (org_id, trace_id),
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);

CREATE INDEX IF NOT EXISTS traces_org_started_idx ON traces (org_id, started_at DESC);

CREATE TABLE IF NOT EXISTS spans (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trace_id text NOT NULL CHECK (trace_id <> ''),
    span_id text NOT NULL CHECK (span_id <> ''),
    parent_span_id text,
    kind text NOT NULL DEFAULT 'internal'
        CHECK (kind IN ('internal', 'llm', 'tool', 'retrieval', 'agent', 'chain')),
    name text,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'error')),
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (org_id, trace_id, span_id),
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);

CREATE INDEX IF NOT EXISTS spans_org_trace_started_idx ON spans (org_id, trace_id, started_at);

CREATE TABLE IF NOT EXISTS decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    environment_id uuid REFERENCES environments(id) ON DELETE SET NULL,
    agent_id uuid REFERENCES agents(id) ON DELETE SET NULL,
    decision_id text NOT NULL CHECK (decision_id ~ '^dec_'),
    trace_id text,
    decision_type text NOT NULL CHECK (decision_type <> ''),
    subject_ref_hash bytea CHECK (subject_ref_hash IS NULL OR octet_length(subject_ref_hash) = 32),
    outcome text,
    risk text NOT NULL DEFAULT 'unknown'
        CHECK (risk IN ('low', 'medium', 'high', 'critical', 'unknown')),
    status text NOT NULL DEFAULT 'recorded'
        CHECK (status IN (
            'recorded', 'pending_review', 'approved', 'denied', 'executed', 'not_executed'
        )),
    summary text,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    ledger_event_id text,
    occurred_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, decision_id)
);

CREATE INDEX IF NOT EXISTS decisions_org_occurred_idx ON decisions (org_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS decisions_org_agent_idx ON decisions (org_id, agent_id);
CREATE INDEX IF NOT EXISTS decisions_org_status_idx ON decisions (org_id, status);
CREATE INDEX IF NOT EXISTS decisions_org_trace_idx ON decisions (org_id, trace_id);

CREATE TABLE IF NOT EXISTS decision_evidence (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    decision_id text NOT NULL,
    kind text NOT NULL CHECK (kind <> ''),
    label text NOT NULL CHECK (label <> ''),
    content_ref text,
    content_hash bytea CHECK (content_hash IS NULL OR octet_length(content_hash) = 32),
    source_event_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, decision_id) REFERENCES decisions (org_id, decision_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS decision_evidence_org_decision_idx
    ON decision_evidence (org_id, decision_id);

-- ---------------------------------------------------------------------------
-- Immutability triggers
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION vl_block_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is not permitted on append-only table %', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege',
              HINT = 'Ledger rows are immutable; append a compensating event instead.';
END;
$$;

DROP TRIGGER IF EXISTS ledger_events_no_update_delete ON ledger_events;
CREATE TRIGGER ledger_events_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_events
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_events_no_truncate ON ledger_events;
CREATE TRIGGER ledger_events_no_truncate
    BEFORE TRUNCATE ON ledger_events
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_idempotency_no_update_delete ON ledger_idempotency;
CREATE TRIGGER ledger_idempotency_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_idempotency
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_idempotency_no_truncate ON ledger_idempotency;
CREATE TRIGGER ledger_idempotency_no_truncate
    BEFORE TRUNCATE ON ledger_idempotency
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_checkpoints_no_update_delete ON ledger_checkpoints;
CREATE TRIGGER ledger_checkpoints_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_checkpoints
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_checkpoints_no_truncate ON ledger_checkpoints;
CREATE TRIGGER ledger_checkpoints_no_truncate
    BEFORE TRUNCATE ON ledger_checkpoints
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_anchors_no_update_delete ON ledger_anchors;
CREATE TRIGGER ledger_anchors_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_anchors
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS ledger_anchors_no_truncate ON ledger_anchors;
CREATE TRIGGER ledger_anchors_no_truncate
    BEFORE TRUNCATE ON ledger_anchors
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

-- encryption_keys: the shredder may only destroy a key, once.
CREATE OR REPLACE FUNCTION vl_guard_encryption_key_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'encryption keys cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.status = 'destroyed' THEN
        RAISE EXCEPTION 'encryption key % is already destroyed', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.org_id IS DISTINCT FROM OLD.org_id
        OR NEW.kind IS DISTINCT FROM OLD.kind
        OR NEW.algorithm IS DISTINCT FROM OLD.algorithm
        OR NEW.kek_id IS DISTINCT FROM OLD.kek_id
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.wrapped_key IS NOT NULL
        OR NEW.status <> 'destroyed'
        OR NEW.destroyed_at IS NULL
        OR NEW.destroy_reason IS NULL THEN
        RAISE EXCEPTION 'encryption key % may only be destroyed (crypto-shredding)', OLD.id
            USING ERRCODE = 'insufficient_privilege',
                  HINT = 'Set wrapped_key = NULL, status = destroyed, destroyed_at and destroy_reason.';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS encryption_keys_guard_update_delete ON encryption_keys;
CREATE TRIGGER encryption_keys_guard_update_delete
    BEFORE UPDATE OR DELETE ON encryption_keys
    FOR EACH ROW EXECUTE FUNCTION vl_guard_encryption_key_mutation();

DROP TRIGGER IF EXISTS encryption_keys_no_truncate ON encryption_keys;
CREATE TRIGGER encryption_keys_no_truncate
    BEFORE TRUNCATE ON encryption_keys
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------

ALTER TABLE signing_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE signing_keys FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS signing_keys_tenant_isolation ON signing_keys;
CREATE POLICY signing_keys_tenant_isolation ON signing_keys
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE encryption_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE encryption_keys FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS encryption_keys_tenant_isolation ON encryption_keys;
CREATE POLICY encryption_keys_tenant_isolation ON encryption_keys
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE ledger_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ledger_events_tenant_isolation ON ledger_events;
CREATE POLICY ledger_events_tenant_isolation ON ledger_events
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE ledger_idempotency ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_idempotency FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ledger_idempotency_tenant_isolation ON ledger_idempotency;
CREATE POLICY ledger_idempotency_tenant_isolation ON ledger_idempotency
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE ledger_checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_checkpoints FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ledger_checkpoints_tenant_isolation ON ledger_checkpoints;
CREATE POLICY ledger_checkpoints_tenant_isolation ON ledger_checkpoints
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE ledger_anchors ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_anchors FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ledger_anchors_tenant_isolation ON ledger_anchors;
CREATE POLICY ledger_anchors_tenant_isolation ON ledger_anchors
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE agents ENABLE ROW LEVEL SECURITY;
ALTER TABLE agents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS agents_tenant_isolation ON agents;
CREATE POLICY agents_tenant_isolation ON agents
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE traces ENABLE ROW LEVEL SECURITY;
ALTER TABLE traces FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS traces_tenant_isolation ON traces;
CREATE POLICY traces_tenant_isolation ON traces
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE spans ENABLE ROW LEVEL SECURITY;
ALTER TABLE spans FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS spans_tenant_isolation ON spans;
CREATE POLICY spans_tenant_isolation ON spans
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE decisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS decisions_tenant_isolation ON decisions;
CREATE POLICY decisions_tenant_isolation ON decisions
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE decision_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE decision_evidence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS decision_evidence_tenant_isolation ON decision_evidence;
CREATE POLICY decision_evidence_tenant_isolation ON decision_evidence
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
