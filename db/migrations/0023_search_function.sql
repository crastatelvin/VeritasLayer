-- 0023_search_function.sql — tenant-scoped full-text search across projections.
--
-- The GIN expression indexes from 0014_search.sql can only be used when the
-- tsquery match is evaluated as an index qual. Forced RLS treats non-leakproof
-- operators (including tsvector @@ tsquery) as a security barrier qual, so the
-- planner could not push the FTS predicate into the GIN index and every search
-- scanned the tenant's whole hot window. These SECURITY DEFINER functions follow
-- the narrow lookup pattern of vl_auth_session / vl_checkpoint_candidates: they
-- run as the schema owner (BYPASSRLS) but every query and join is explicitly
-- scoped to p_org_id, the authenticated caller's organisation.
--
-- A broad query can match the entire hot window; sorting every match and
-- building ts_headline snippets for every match took seconds at 100k rows. Each
-- kind first probes a bounded slice of its recent-window index (index scan,
-- stop after the page fills), which is O(page) when most rows match. If the
-- slice does not fill the page (selective or sparse search), it falls back to
-- the GIN expression index and sorts only matching rows. Ranking and headlines
-- are computed only for the final branch page.

CREATE OR REPLACE FUNCTION vl_search_kind(
    p_org_id uuid,
    p_branch_kind text,
    p_query text,
    p_requested_kind text,
    p_project_id uuid,
    p_from_time timestamptz,
    p_to_time timestamptz,
    p_cursor_ts timestamptz,
    p_cursor_kind text,
    p_cursor_id text,
    p_limit integer
)
RETURNS TABLE (
    kind text,
    id text,
    title text,
    subtitle text,
    project_id uuid,
    occurred_at timestamptz,
    rank real,
    snippet text
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_tsq tsquery := websearch_to_tsquery('english', p_query);
    v_probe_depth integer := GREATEST(p_limit * 5, 128);
    v_ids text[];
    v_sources uuid[];
    v_projects uuid[];
    v_occs timestamptz[];
BEGIN
    IF numnode(v_tsq) = 0 THEN
        RETURN;
    END IF;
    IF p_requested_kind IS NOT NULL AND p_requested_kind <> p_branch_kind THEN
        RETURN;
    END IF;

    IF p_branch_kind = 'decision' THEN
        SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
        INTO v_ids, v_sources, v_projects, v_occs
        FROM (
            SELECT d.decision_id AS id,
                   NULL::uuid AS source_id,
                   d.project_id,
                   d.occurred_at
            FROM (
                SELECT d0.id, d0.decision_id, d0.project_id, d0.occurred_at,
                       d0.summary, d0.decision_type, d0.outcome
                FROM public.decisions d0
                WHERE d0.org_id = p_org_id
                  AND (p_project_id IS NULL OR d0.project_id = p_project_id)
                  AND (p_from_time IS NULL OR d0.occurred_at >= p_from_time)
                  AND (p_to_time IS NULL OR d0.occurred_at <= p_to_time)
                  AND (p_cursor_ts IS NULL OR d0.occurred_at <= p_cursor_ts)
                  AND (
                      p_cursor_ts IS NULL
                      OR (d0.occurred_at, 'decision'::text, d0.decision_id)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                ORDER BY d0.occurred_at DESC, d0.id DESC
                LIMIT v_probe_depth
            ) d
            WHERE to_tsvector(
                      'english',
                      coalesce(d.summary, '') || ' ' || d.decision_type || ' '
                          || coalesce(d.outcome, '')
                  ) @@ v_tsq
            ORDER BY d.occurred_at DESC, d.decision_id DESC
            LIMIT p_limit
        ) s;

        IF v_ids IS NULL OR cardinality(v_ids) < p_limit THEN
            SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
            INTO v_ids, v_sources, v_projects, v_occs
            FROM (
                SELECT d.decision_id AS id,
                       NULL::uuid AS source_id,
                       d.project_id,
                       d.occurred_at
                FROM public.decisions d
                WHERE d.org_id = p_org_id
                  AND (p_project_id IS NULL OR d.project_id = p_project_id)
                  AND (p_from_time IS NULL OR d.occurred_at >= p_from_time)
                  AND (p_to_time IS NULL OR d.occurred_at <= p_to_time)
                  AND (
                      p_cursor_ts IS NULL
                      OR (d.occurred_at, 'decision'::text, d.decision_id)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                  AND to_tsvector(
                          'english',
                          coalesce(d.summary, '') || ' ' || d.decision_type || ' '
                              || coalesce(d.outcome, '')
                      ) @@ v_tsq
                ORDER BY d.occurred_at DESC, d.decision_id DESC
                LIMIT p_limit
            ) s;
        END IF;

        IF v_ids IS NOT NULL THEN
            RETURN QUERY
            SELECT 'decision'::text,
                   p.id,
                   coalesce(d.summary, d.decision_type),
                   concat_ws(' · ', da.name, d.decision_type, d.outcome),
                   p.project_id,
                   p.occurred_at,
                   ts_rank(
                       to_tsvector(
                           'english',
                           coalesce(d.summary, '') || ' ' || d.decision_type || ' '
                               || coalesce(d.outcome, '')
                       ),
                       v_tsq
                   ),
                   ts_headline(
                       'english',
                       coalesce(d.summary, d.decision_type),
                       v_tsq,
                       'MaxFragments=2, MaxWords=24, MinWords=6'
                   )
            FROM unnest(v_ids, v_sources, v_projects, v_occs)
                 AS p(id, source_id, project_id, occurred_at)
            JOIN public.decisions d
              ON d.org_id = p_org_id AND d.decision_id = p.id
            LEFT JOIN public.agents da
              ON da.id = d.agent_id AND da.org_id = d.org_id
            ORDER BY p.occurred_at DESC, p.id DESC;
        END IF;
        RETURN;
    END IF;

    IF p_branch_kind = 'trace' THEN
        SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
        INTO v_ids, v_sources, v_projects, v_occs
        FROM (
            SELECT t.trace_id AS id,
                   NULL::uuid AS source_id,
                   t.project_id,
                   t.started_at AS occurred_at
            FROM (
                SELECT t0.id, t0.trace_id, t0.project_id, t0.started_at, t0.name
                FROM public.traces t0
                WHERE t0.org_id = p_org_id
                  AND (p_project_id IS NULL OR t0.project_id = p_project_id)
                  AND (p_from_time IS NULL OR t0.started_at >= p_from_time)
                  AND (p_to_time IS NULL OR t0.started_at <= p_to_time)
                  AND (p_cursor_ts IS NULL OR t0.started_at <= p_cursor_ts)
                  AND (
                      p_cursor_ts IS NULL
                      OR (t0.started_at, 'trace'::text, t0.trace_id)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                ORDER BY t0.started_at DESC, t0.trace_id DESC
                LIMIT v_probe_depth
            ) t
            WHERE to_tsvector('english', coalesce(t.name, '')) @@ v_tsq
            ORDER BY t.started_at DESC, t.trace_id DESC
            LIMIT p_limit
        ) s;

        IF v_ids IS NULL OR cardinality(v_ids) < p_limit THEN
            SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
            INTO v_ids, v_sources, v_projects, v_occs
            FROM (
                SELECT t.trace_id AS id,
                       NULL::uuid AS source_id,
                       t.project_id,
                       t.started_at AS occurred_at
                FROM public.traces t
                WHERE t.org_id = p_org_id
                  AND (p_project_id IS NULL OR t.project_id = p_project_id)
                  AND (p_from_time IS NULL OR t.started_at >= p_from_time)
                  AND (p_to_time IS NULL OR t.started_at <= p_to_time)
                  AND (
                      p_cursor_ts IS NULL
                      OR (t.started_at, 'trace'::text, t.trace_id)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                  AND to_tsvector('english', coalesce(t.name, '')) @@ v_tsq
                ORDER BY t.started_at DESC, t.trace_id DESC
                LIMIT p_limit
            ) s;
        END IF;

        IF v_ids IS NOT NULL THEN
            RETURN QUERY
            SELECT 'trace'::text,
                   p.id,
                   coalesce(t.name, t.trace_id),
                   concat_ws(' · ', t.status, ta.name),
                   p.project_id,
                   p.occurred_at,
                   ts_rank(to_tsvector('english', coalesce(t.name, '')), v_tsq),
                   ts_headline(
                       'english',
                       coalesce(t.name, t.trace_id),
                       v_tsq,
                       'MaxFragments=2, MaxWords=24, MinWords=6'
                   )
            FROM unnest(v_ids, v_sources, v_projects, v_occs)
                 AS p(id, source_id, project_id, occurred_at)
            JOIN public.traces t
              ON t.org_id = p_org_id AND t.trace_id = p.id
            LEFT JOIN public.agents ta
              ON ta.id = t.agent_id AND ta.org_id = t.org_id
            ORDER BY p.occurred_at DESC, p.id DESC;
        END IF;
        RETURN;
    END IF;

    IF p_branch_kind = 'agent' THEN
        SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
               array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
        INTO v_ids, v_sources, v_projects, v_occs
        FROM (
            SELECT a.id::text AS id,
                   a.id AS source_id,
                   a.project_id,
                   a.created_at AS occurred_at
            FROM (
                SELECT a0.id, a0.name, a0.version, a0.project_id, a0.created_at
                FROM public.agents a0
                WHERE a0.org_id = p_org_id
                  AND (p_project_id IS NULL OR a0.project_id = p_project_id)
                  AND (p_from_time IS NULL OR a0.created_at >= p_from_time)
                  AND (p_to_time IS NULL OR a0.created_at <= p_to_time)
                  AND (p_cursor_ts IS NULL OR a0.created_at <= p_cursor_ts)
                  AND (
                      p_cursor_ts IS NULL
                      OR (a0.created_at, 'agent'::text, a0.id::text)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                ORDER BY a0.created_at DESC, a0.id DESC
                LIMIT v_probe_depth
            ) a
            WHERE to_tsvector('english', a.name || ' ' || a.version) @@ v_tsq
            ORDER BY a.created_at DESC, a.id::text DESC
            LIMIT p_limit
        ) s;

        IF v_ids IS NULL OR cardinality(v_ids) < p_limit THEN
            SELECT array_agg(s.id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.source_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.project_id ORDER BY s.occurred_at DESC, s.id DESC),
                   array_agg(s.occurred_at ORDER BY s.occurred_at DESC, s.id DESC)
            INTO v_ids, v_sources, v_projects, v_occs
            FROM (
                SELECT a.id::text AS id,
                       a.id AS source_id,
                       a.project_id,
                       a.created_at AS occurred_at
                FROM public.agents a
                WHERE a.org_id = p_org_id
                  AND (p_project_id IS NULL OR a.project_id = p_project_id)
                  AND (p_from_time IS NULL OR a.created_at >= p_from_time)
                  AND (p_to_time IS NULL OR a.created_at <= p_to_time)
                  AND (
                      p_cursor_ts IS NULL
                      OR (a.created_at, 'agent'::text, a.id::text)
                         < (p_cursor_ts, p_cursor_kind, p_cursor_id)
                  )
                  AND to_tsvector('english', a.name || ' ' || a.version) @@ v_tsq
                ORDER BY a.created_at DESC, a.id::text DESC
                LIMIT p_limit
            ) s;
        END IF;

        IF v_ids IS NOT NULL THEN
            RETURN QUERY
            SELECT 'agent'::text,
                   p.id,
                   a.name,
                   concat_ws(' · ', a.version, a.risk_class),
                   p.project_id,
                   p.occurred_at,
                   ts_rank(to_tsvector('english', a.name || ' ' || a.version), v_tsq),
                   ts_headline(
                       'english',
                       a.name || ' ' || a.version,
                       v_tsq,
                       'MaxFragments=2, MaxWords=24, MinWords=6'
                   )
            FROM unnest(v_ids, v_sources, v_projects, v_occs)
                 AS p(id, source_id, project_id, occurred_at)
            JOIN public.agents a
              ON a.org_id = p_org_id AND a.id = p.source_id
            ORDER BY p.occurred_at DESC, p.id DESC;
        END IF;
        RETURN;
    END IF;
END;
$$;

REVOKE ALL ON FUNCTION vl_search_kind(uuid, text, text, text, uuid, timestamptz, timestamptz, timestamptz, text, text, integer) FROM PUBLIC;

CREATE OR REPLACE FUNCTION vl_search(
    p_org_id uuid,
    p_query text,
    p_kind text DEFAULT NULL,
    p_project_id uuid DEFAULT NULL,
    p_from_time timestamptz DEFAULT NULL,
    p_to_time timestamptz DEFAULT NULL,
    p_cursor_ts timestamptz DEFAULT NULL,
    p_cursor_kind text DEFAULT NULL,
    p_cursor_id text DEFAULT NULL,
    p_limit integer DEFAULT 50
)
RETURNS TABLE (
    kind text,
    id text,
    title text,
    subtitle text,
    project_id uuid,
    occurred_at timestamptz,
    rank real,
    snippet text
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT r.*
    FROM (
        SELECT * FROM public.vl_search_kind(
            p_org_id, 'decision', p_query, p_kind, p_project_id,
            p_from_time, p_to_time, p_cursor_ts, p_cursor_kind, p_cursor_id, p_limit
        )
        UNION ALL
        SELECT * FROM public.vl_search_kind(
            p_org_id, 'trace', p_query, p_kind, p_project_id,
            p_from_time, p_to_time, p_cursor_ts, p_cursor_kind, p_cursor_id, p_limit
        )
        UNION ALL
        SELECT * FROM public.vl_search_kind(
            p_org_id, 'agent', p_query, p_kind, p_project_id,
            p_from_time, p_to_time, p_cursor_ts, p_cursor_kind, p_cursor_id, p_limit
        )
    ) r
    ORDER BY r.occurred_at DESC, r.kind, r.id
    LIMIT p_limit
$$;

REVOKE ALL ON FUNCTION vl_search(uuid, text, text, uuid, timestamptz, timestamptz, timestamptz, text, text, integer) FROM PUBLIC;
