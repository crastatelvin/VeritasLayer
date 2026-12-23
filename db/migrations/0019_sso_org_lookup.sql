-- 0019_sso_org_lookup.sql — unauthenticated org lookup for SSO login.
--
-- The SSO start endpoint must resolve an organization by slug before any tenant
-- context exists, but `orgs` is protected by forced RLS. This narrow SECURITY
-- DEFINER function returns only the public org identity (id, name, slug).

CREATE OR REPLACE FUNCTION vl_org_by_slug(p_slug text)
RETURNS TABLE (id uuid, name text, slug citext)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT o.id, o.name, o.slug FROM orgs o WHERE o.slug = p_slug::citext LIMIT 1;
$$;

REVOKE ALL ON FUNCTION vl_org_by_slug(text) FROM PUBLIC;
-- EXECUTE for veritas_app is granted by scripts/db_roles.sql, which runs after
-- migrations (the runtime role may not exist yet on a fresh database).
