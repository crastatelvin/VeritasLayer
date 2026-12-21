-- 0003_auth.sql — login rate limiting and cross-tenant authentication lookups.
--
-- Authentication happens before a tenant context exists: login resolves a user's
-- memberships, a session cookie resolves to its org, and an API key resolves to its
-- org. Under forced RLS the runtime role cannot read those rows yet, so the three
-- lookups below are narrow SECURITY DEFINER functions. They are owned by the
-- migration/owner role (which deployments give BYPASSRLS), take an exact secret or
-- id as input, return only the columns needed, and are not executable by PUBLIC
-- (execute is granted to veritas_app in scripts/db_roles.sql).

CREATE TABLE IF NOT EXISTS rate_limits (
    key text NOT NULL,
    window_start timestamptz NOT NULL,
    count integer NOT NULL DEFAULT 0 CHECK (count >= 0),
    PRIMARY KEY (key, window_start)
);

CREATE INDEX IF NOT EXISTS rate_limits_window_idx ON rate_limits (window_start);

CREATE OR REPLACE FUNCTION vl_auth_memberships(p_user_id uuid)
RETURNS TABLE (org_id uuid, role text, org_name text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT m.org_id, m.role, o.name
    FROM public.org_memberships m
    JOIN public.orgs o ON o.id = m.org_id
    WHERE m.user_id = p_user_id
    ORDER BY m.created_at, m.org_id
$$;

CREATE OR REPLACE FUNCTION vl_auth_session(p_token_hash text)
RETURNS TABLE (
    session_id uuid,
    user_id uuid,
    org_id uuid,
    csrf_hash text,
    expires_at timestamptz,
    last_used_at timestamptz,
    revoked_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT s.id, s.user_id, s.org_id, s.csrf_hash, s.expires_at, s.last_used_at, s.revoked_at
    FROM public.sessions s
    WHERE s.token_hash = p_token_hash
$$;

CREATE OR REPLACE FUNCTION vl_auth_api_key(p_key_hash text)
RETURNS TABLE (
    key_id uuid,
    org_id uuid,
    project_id uuid,
    scopes text[],
    expires_at timestamptz,
    revoked_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT k.id, k.org_id, k.project_id, k.scopes, k.expires_at, k.revoked_at
    FROM public.api_keys k
    WHERE k.key_hash = p_key_hash
$$;

REVOKE ALL ON FUNCTION vl_auth_memberships(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION vl_auth_session(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION vl_auth_api_key(text) FROM PUBLIC;
