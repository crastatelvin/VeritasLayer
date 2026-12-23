-- 0020_email_tokens.sql — team invitations and password reset tokens.
--
-- Invitations are tenant records (RLS forced). Accepting one happens before
-- authentication, so the token lookup goes through the narrow SECURITY DEFINER
-- function vl_invitation_by_token. Password reset tokens are user-scoped like
-- users/sessions and are looked up directly by hash.

CREATE TABLE IF NOT EXISTS org_invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    email citext NOT NULL,
    role text NOT NULL CHECK (role IN (
        'admin', 'compliance_officer', 'approver', 'developer', 'auditor', 'viewer'
    )),
    token_hash text NOT NULL UNIQUE CHECK (token_hash <> ''),
    invited_by uuid REFERENCES users(id) ON DELETE SET NULL,
    expires_at timestamptz NOT NULL,
    accepted_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS org_invitations_org_idx
    ON org_invitations (org_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS org_invitations_pending_idx
    ON org_invitations (org_id, email)
    WHERE accepted_at IS NULL AND revoked_at IS NULL;

ALTER TABLE org_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_invitations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_invitations_tenant_isolation ON org_invitations;
CREATE POLICY org_invitations_tenant_isolation ON org_invitations
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE CHECK (token_hash <> ''),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS password_reset_tokens_user_idx
    ON password_reset_tokens (user_id, created_at DESC);

CREATE OR REPLACE FUNCTION vl_invitation_by_token(p_token_hash text)
RETURNS TABLE (
    id uuid,
    org_id uuid,
    email citext,
    role text,
    expires_at timestamptz,
    accepted_at timestamptz,
    revoked_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT i.id, i.org_id, i.email, i.role, i.expires_at, i.accepted_at, i.revoked_at
    FROM org_invitations i WHERE i.token_hash = p_token_hash LIMIT 1;
$$;

REVOKE ALL ON FUNCTION vl_invitation_by_token(text) FROM PUBLIC;
-- EXECUTE for veritas_app is granted by scripts/db_roles.sql (runs after migrations).
