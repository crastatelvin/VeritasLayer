-- 0017_mfa_sessions.sql — TOTP replay protection and MFA recovery codes.
--
-- users.mfa_secret_enc / mfa_enabled already exist (0001). This adds the last
-- accepted TOTP counter (a code can never be replayed) and one-time recovery
-- code hashes. These tables are user-scoped, not tenant-scoped: a user is global
-- across organizations, so there is no org_id / RLS policy here.

ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_last_counter bigint;

CREATE TABLE IF NOT EXISTS mfa_recovery_codes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash text NOT NULL CHECK (code_hash <> ''),
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, code_hash)
);

CREATE INDEX IF NOT EXISTS mfa_recovery_codes_user_idx ON mfa_recovery_codes (user_id);
