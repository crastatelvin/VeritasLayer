-- 0021_session_revoke.sql — revoke every session of a user across organizations.
--
-- Password reset runs before any tenant context exists, but `sessions` is a
-- tenant table under forced RLS. This narrow SECURITY DEFINER function performs
-- exactly one operation (revoke all live sessions for a user) and returns the
-- number of revoked rows.

CREATE OR REPLACE FUNCTION vl_revoke_user_sessions(p_user_id uuid)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    revoked integer;
BEGIN
    UPDATE sessions SET revoked_at = now()
    WHERE user_id = p_user_id AND revoked_at IS NULL;
    GET DIAGNOSTICS revoked = ROW_COUNT;
    RETURN revoked;
END;
$$;

REVOKE ALL ON FUNCTION vl_revoke_user_sessions(uuid) FROM PUBLIC;
-- EXECUTE for veritas_app is granted by scripts/db_roles.sql.
