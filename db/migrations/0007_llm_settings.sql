-- 0007_llm_settings.sql — per-tenant LLM (BYOK) configuration.
--
-- Provider API keys are never stored in plaintext: api_key_enc is AES-256-GCM
-- ciphertext sealed with the tenant DEK (AAD binds org/provider/version), and only
-- the last four characters are kept for display. Provider-specific fields never
-- leave the adapter layer; this table stores neutral configuration.

CREATE TABLE IF NOT EXISTS tenant_llm_settings (
    org_id uuid PRIMARY KEY REFERENCES orgs(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('none', 'openai', 'anthropic', 'google', 'openai_compatible')),
    model text,
    base_url text,
    api_key_enc bytea,
    key_last4 text CHECK (key_last4 IS NULL OR length(key_last4) <= 4),
    updated_by uuid REFERENCES users(id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((api_key_enc IS NULL) = (key_last4 IS NULL))
);

ALTER TABLE tenant_llm_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_llm_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_llm_settings_tenant_isolation ON tenant_llm_settings;
CREATE POLICY tenant_llm_settings_tenant_isolation ON tenant_llm_settings
    USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
    WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
