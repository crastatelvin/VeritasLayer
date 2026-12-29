-- db_roles.sql — runtime and migration roles plus least-privilege grants.
--
-- Idempotent: safe to run repeatedly after every migration. Run it as a role that can
-- create roles (locally the OS user / CI postgres superuser):
--
--   make db-roles
--
-- Roles:
--   veritas_app       runtime role for vl-api / vl-worker. Non-superuser, NOBYPASSRLS,
--                     NOLOGIN locally (deployments provision a login/password or IAM auth).
--   veritas_migrator  schema-owner role used by deployments to run migrations. Not used by
--                     the application at runtime. Locally the connected OS user acts as owner.
--
-- The ledger tables are append-only for the runtime role: INSERT/SELECT only. The
-- encryption_keys table additionally allows the shredder to destroy a key, enforced by a
-- trigger transition check (0002_ledger.sql).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veritas_app') THEN
        CREATE ROLE veritas_app
            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'veritas_migrator') THEN
        CREATE ROLE veritas_migrator
            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END;
$$;

-- The schema-owner role may bypass RLS so the SECURITY DEFINER authentication
-- lookups (0003_auth.sql) can read identity rows before a tenant context exists.
-- The runtime role veritas_app never bypasses RLS.
ALTER ROLE veritas_migrator BYPASSRLS;

-- Let the current operator switch into the roles (SET ROLE) for migrations and tests.
DO $$
BEGIN
    EXECUTE format('GRANT veritas_app, veritas_migrator TO %I', current_user);
END;
$$;

GRANT USAGE ON SCHEMA public TO veritas_app;

-- Migration metadata is read-only for the runtime (readiness probe).
GRANT SELECT ON schema_migrations TO veritas_app;

-- Identity and tenancy: full DML, still constrained by RLS.
GRANT SELECT, INSERT, UPDATE, DELETE ON
    orgs, users, org_memberships, projects, environments, project_members, sessions, api_keys
TO veritas_app;

-- Ledger evidence: append-only.
GRANT SELECT, INSERT ON
    ledger_events, ledger_idempotency, ledger_checkpoints, ledger_anchors
TO veritas_app;

-- Signing keys are managed (retire/rotate) but never deleted.
GRANT SELECT, INSERT, UPDATE ON signing_keys TO veritas_app;

-- Encryption keys: the shredder may only destroy (trigger enforces the transition).
GRANT SELECT, INSERT ON encryption_keys TO veritas_app;
GRANT UPDATE (wrapped_key, status, destroyed_at, destroy_reason) ON encryption_keys TO veritas_app;

-- Rebuildable capture projections.
GRANT SELECT, INSERT, UPDATE, DELETE ON
    agents, traces, spans, decisions, decision_evidence
TO veritas_app;

-- Identity sequence for ledger_events.global_seq.
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO veritas_app;

-- Login rate limiting (fixed windows, hashed keys; no tenant data).
GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limits TO veritas_app;

-- Per-tenant LLM configuration (0007_llm_settings.sql).
GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_llm_settings TO veritas_app;

-- Derived explanation artifacts (0006_explanations.sql): append + supersede only.
GRANT SELECT, INSERT, UPDATE ON explanations TO veritas_app;

-- Export jobs and artifacts (0005_exports.sql); expiry is handled by the app.
GRANT SELECT, INSERT, UPDATE ON evidence_exports TO veritas_app;

-- Worker job queue and checkpoint discovery (0004_jobs.sql).
GRANT SELECT, INSERT, UPDATE, DELETE ON jobs TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_checkpoint_candidates(integer, integer, integer) TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_search(uuid, text, text, uuid, timestamptz, timestamptz, timestamptz, text, text, integer) TO veritas_app;

-- Policies (0008_policies.sql): versions are immutable once activated (triggers).
GRANT SELECT, INSERT, UPDATE ON policies, policy_versions TO veritas_app;
GRANT SELECT, INSERT ON policy_evaluations TO veritas_app;
-- Policy simulations (0009_policy_simulations.sql): mutable job records, never ledgered.
GRANT SELECT, INSERT, UPDATE ON policy_simulations TO veritas_app;
-- Approvals (0010_approvals.sql): decisions update the row; actions are append-only.
GRANT SELECT, INSERT, UPDATE ON approvals TO veritas_app;
GRANT SELECT, INSERT ON approval_actions TO veritas_app;
-- Incidents (0011_incidents.sql): timeline is append-only; links can be removed.
GRANT SELECT, INSERT, UPDATE ON incidents TO veritas_app;
GRANT SELECT, INSERT ON incident_events TO veritas_app;
GRANT SELECT, INSERT, DELETE ON incident_links TO veritas_app;
-- Compliance (0012_compliance.sql): catalog is global read-mostly data seeded from
-- versioned YAML; evidence is tenant-scoped and recomputed/attested by the API.
GRANT SELECT, INSERT, UPDATE ON compliance_frameworks, compliance_controls TO veritas_app;
GRANT SELECT, INSERT, UPDATE ON control_evidence TO veritas_app;
-- Data lifecycle (0013_data_lifecycle.sql): policies/holds/DSAR are mutable tenant
-- records; key_destroyed_audit is append-only (triggers reject changes).
GRANT SELECT, INSERT, UPDATE ON retention_policies, legal_holds, dsar_requests TO veritas_app;
GRANT SELECT, INSERT, UPDATE ON data_subjects TO veritas_app;
GRANT SELECT, INSERT ON key_destroyed_audit TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_retention_orgs(integer) TO veritas_app;
-- Webhooks (0015_webhooks.sql): subscriptions are mutable tenant records;
-- deliveries are an attempt log written by the API and the delivery worker.
GRANT SELECT, INSERT, UPDATE, DELETE ON webhooks TO veritas_app;
GRANT SELECT, INSERT, UPDATE ON webhook_deliveries TO veritas_app;
-- Usage (0016_usage.sql): monthly meters written by ingest/explain in-band.
GRANT SELECT, INSERT, UPDATE ON usage_meters TO veritas_app;
-- Email flows (0020_email_tokens.sql): invitations are tenant records; reset
-- tokens are user-scoped. The pre-auth invitation lookup is granted below.
GRANT SELECT, INSERT, UPDATE, DELETE ON org_invitations TO veritas_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON password_reset_tokens TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_invitation_by_token(text) TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_revoke_user_sessions(uuid) TO veritas_app;
-- MFA (0017_mfa_sessions.sql): recovery codes are one-time rows per user.
GRANT SELECT, INSERT, UPDATE, DELETE ON mfa_recovery_codes TO veritas_app;
-- SSO (0018_sso.sql): provider configuration is a tenant table.
GRANT SELECT, INSERT, UPDATE, DELETE ON sso_providers TO veritas_app;

-- Narrow cross-tenant lookups used before a tenant context exists (0003_auth.sql).
GRANT EXECUTE ON FUNCTION vl_auth_memberships(uuid) TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_auth_session(text) TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_auth_api_key(text) TO veritas_app;
GRANT EXECUTE ON FUNCTION vl_org_by_slug(text) TO veritas_app;
