-- 0018_sso.sql — OIDC SSO provider configuration per organization.
--
-- The client secret is stored encrypted with the tenant data key and is never
-- returned by the API. Login state (state/nonce/PKCE verifier) is sealed in a
-- short-lived HttpOnly cookie instead of a table, so the callback needs no
-- pre-authentication database row. Tenant table: RLS enabled and forced.

CREATE TABLE IF NOT EXISTS sso_providers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    issuer text NOT NULL CHECK (issuer <> ''),
    client_id text NOT NULL CHECK (client_id <> ''),
    client_secret_enc bytea NOT NULL CHECK (octet_length(client_secret_enc) > 0),
    scopes text NOT NULL DEFAULT 'openid email profile',
    allowed_domains text[] NOT NULL DEFAULT '{}'::text[],
    default_role text NOT NULL DEFAULT 'viewer' CHECK (default_role IN (
        'admin', 'compliance_officer', 'approver', 'developer', 'auditor', 'viewer'
    )),
    group_role_map jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(group_role_map) = 'object'),
    enabled boolean NOT NULL DEFAULT true,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, issuer)
);

CREATE INDEX IF NOT EXISTS sso_providers_org_idx ON sso_providers (org_id, created_at);

ALTER TABLE sso_providers ENABLE ROW LEVEL SECURITY;
ALTER TABLE sso_providers FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS sso_providers_tenant_isolation ON sso_providers;
CREATE POLICY sso_providers_tenant_isolation ON sso_providers
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
