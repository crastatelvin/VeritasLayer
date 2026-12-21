-- 0004_jobs.sql — durable job queue and cross-tenant checkpoint discovery.
--
-- jobs is a worker-internal table (no tenant data, no org_id, no RLS): payloads
-- carry org/stream identifiers only. Workers claim rows with FOR UPDATE SKIP
-- LOCKED and a lease; expired leases are reclaimable, so a crashed worker never
-- strands a job.
--
-- Checkpointing runs in the worker but must discover streams across tenants
-- before it has a tenant context, so vl_checkpoint_candidates is a narrow
-- SECURITY DEFINER function (owned by the schema-owner role with BYPASSRLS in
-- deployments, like the auth lookups in 0003).

CREATE TABLE IF NOT EXISTS jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind <> ''),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'done', 'failed', 'dead')),
    run_at timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    locked_by text,
    locked_at timestamptz,
    lease_expires_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'running') = (locked_by IS NOT NULL)),
    CHECK ((status = 'running') = (lease_expires_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS jobs_claim_idx ON jobs (run_at, id)
    WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS jobs_kind_status_idx ON jobs (kind, status);
CREATE INDEX IF NOT EXISTS jobs_status_updated_idx ON jobs (status, updated_at);

CREATE OR REPLACE FUNCTION vl_checkpoint_candidates(
    p_limit integer DEFAULT 100,
    p_min_interval_seconds integer DEFAULT 60,
    p_min_events integer DEFAULT 1000
)
RETURNS TABLE (
    org_id uuid,
    stream_id text,
    head_seq bigint,
    checkpointed_seq bigint,
    last_checkpoint_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT e.org_id,
           e.stream_id,
           max(e.seq) AS head_seq,
           COALESCE(c.to_seq, 0) AS checkpointed_seq,
           c.created_at AS last_checkpoint_at
    FROM public.ledger_events e
    LEFT JOIN LATERAL (
        SELECT cp.to_seq, cp.created_at
        FROM public.ledger_checkpoints cp
        WHERE cp.org_id = e.org_id AND cp.stream_id = e.stream_id
        ORDER BY cp.to_seq DESC
        LIMIT 1
    ) c ON true
    GROUP BY e.org_id, e.stream_id, c.to_seq, c.created_at
    HAVING max(e.seq) > COALESCE(c.to_seq, 0)
       AND (
           c.created_at IS NULL
           OR c.created_at < now() - make_interval(secs => p_min_interval_seconds)
           OR max(e.seq) - COALESCE(c.to_seq, 0) >= p_min_events
       )
    ORDER BY min(e.global_seq)
    LIMIT p_limit
$$;

REVOKE ALL ON FUNCTION vl_checkpoint_candidates(integer, integer, integer) FROM PUBLIC;
