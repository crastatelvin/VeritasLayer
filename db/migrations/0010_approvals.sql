-- 0010_approvals.sql — human oversight queue with signed attestations.
--
-- An approval is a request for a human decision (created by a require_approval
-- policy result, by API or manually). Approvers decide with a written reason;
-- every action is appended to approval_actions with an Ed25519 attestation over
-- the canonical decision record, and requested/decided/escalated transitions are
-- mirrored into the governance ledger stream by the API. Separation of duties
-- (requester != approver) and role requirements are enforced in the service.
--
-- Statuses: pending -> approved | denied | expired | cancelled (terminal).
-- Partial approvals keep the row pending until required_approvals is reached.

CREATE TABLE IF NOT EXISTS approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    decision_id text,
    policy_id text,
    policy_version_id uuid REFERENCES policy_versions(id) ON DELETE SET NULL,
    evaluation_id text,
    title text NOT NULL CHECK (title <> ''),
    summary text,
    required_role text NOT NULL CHECK (required_role <> ''),
    escalation_role text,
    assignee_id uuid REFERENCES users(id) ON DELETE SET NULL,
    requester_id uuid REFERENCES users(id) ON DELETE SET NULL,
    require_separate_requester boolean NOT NULL DEFAULT true,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'denied', 'expired', 'cancelled')),
    on_timeout text NOT NULL DEFAULT 'deny' CHECK (on_timeout IN ('allow', 'deny')),
    required_approvals integer NOT NULL DEFAULT 1 CHECK (required_approvals >= 1),
    approval_count integer NOT NULL DEFAULT 0
        CHECK (approval_count >= 0 AND approval_count <= required_approvals),
    due_at timestamptz NOT NULL,
    escalation_at timestamptz,
    escalated_at timestamptz,
    decided_at timestamptz,
    decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS approvals_org_status_due_idx
    ON approvals (org_id, status, due_at);
CREATE INDEX IF NOT EXISTS approvals_org_created_idx ON approvals (org_id, created_at DESC, id);
CREATE INDEX IF NOT EXISTS approvals_org_decision_idx
    ON approvals (org_id, decision_id) WHERE decision_id IS NOT NULL;

-- One approval per (evaluation, policy): worker retries are idempotent. Manual
-- approvals have NULL evaluation ids and never conflict (NULLs are distinct).
CREATE UNIQUE INDEX IF NOT EXISTS approvals_evaluation_policy_idx
    ON approvals (org_id, evaluation_id, policy_id);

CREATE TABLE IF NOT EXISTS approval_actions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    approval_id uuid NOT NULL REFERENCES approvals(id) ON DELETE CASCADE,
    action text NOT NULL CHECK (
        action IN ('requested', 'approved', 'denied', 'expired', 'escalated', 'cancelled')
    ),
    actor_type text NOT NULL CHECK (actor_type IN ('user', 'system', 'api_key')),
    actor_id text,
    reason text,
    reason_hash bytea,
    attestation text,
    attestation_key_id uuid REFERENCES signing_keys(id) ON DELETE SET NULL,
    attestation_payload jsonb,
    ledger_event_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS approval_actions_org_approval_idx
    ON approval_actions (org_id, approval_id, created_at);
-- One approval vote per person per approval.
CREATE UNIQUE INDEX IF NOT EXISTS approval_actions_one_vote_idx
    ON approval_actions (approval_id, actor_id) WHERE action = 'approved';

ALTER TABLE approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE approvals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS approvals_tenant_isolation ON approvals;
CREATE POLICY approvals_tenant_isolation ON approvals
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

ALTER TABLE approval_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE approval_actions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS approval_actions_tenant_isolation ON approval_actions;
CREATE POLICY approval_actions_tenant_isolation ON approval_actions
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

-- ---------------------------------------------------------------------------
-- Guards: identity immutable, terminal approvals final, actions append-only.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION vl_guard_approval_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'approvals cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.org_id IS DISTINCT FROM OLD.org_id
        OR NEW.id IS DISTINCT FROM OLD.id
        OR NEW.project_id IS DISTINCT FROM OLD.project_id
        OR NEW.requester_id IS DISTINCT FROM OLD.requester_id
        OR NEW.required_approvals IS DISTINCT FROM OLD.required_approvals
        OR NEW.on_timeout IS DISTINCT FROM OLD.on_timeout
        OR NEW.due_at IS DISTINCT FROM OLD.due_at
        OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'approval identity is immutable'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.status <> 'pending' AND NEW.status IS DISTINCT FROM OLD.status THEN
        RAISE EXCEPTION 'approval is already final'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS approvals_guard_mutation ON approvals;
CREATE TRIGGER approvals_guard_mutation
    BEFORE UPDATE OR DELETE ON approvals
    FOR EACH ROW EXECUTE FUNCTION vl_guard_approval_mutation();

DROP TRIGGER IF EXISTS approval_actions_no_update_delete ON approval_actions;
CREATE TRIGGER approval_actions_no_update_delete
    BEFORE UPDATE OR DELETE ON approval_actions
    FOR EACH ROW EXECUTE FUNCTION vl_block_mutation();

DROP TRIGGER IF EXISTS approvals_no_truncate ON approvals;
CREATE TRIGGER approvals_no_truncate
    BEFORE TRUNCATE ON approvals
    FOR EACH STATEMENT EXECUTE FUNCTION vl_block_mutation();
