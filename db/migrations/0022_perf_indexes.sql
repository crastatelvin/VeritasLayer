-- 0022_perf_indexes.sql — reference-data indexes for decision list/detail/search.
--
-- The decision feed pages by (occurred_at DESC, id DESC) with optional filters.
-- Composite indexes put the filter column before the sort key so keyset
-- pagination stops after LIMIT rows instead of scanning and sorting the hot
-- window (100k rows/project). Each composite also covers the old single-column
-- index prefix, so the old indexes are dropped to avoid duplicate write cost.

CREATE INDEX IF NOT EXISTS decisions_org_occurred_id_idx
    ON decisions (org_id, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_project_occurred_id_idx
    ON decisions (org_id, project_id, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_agent_occurred_id_idx
    ON decisions (org_id, agent_id, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_status_occurred_id_idx
    ON decisions (org_id, status, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_risk_occurred_id_idx
    ON decisions (org_id, risk, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_outcome_occurred_id_idx
    ON decisions (org_id, outcome, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_type_occurred_id_idx
    ON decisions (org_id, decision_type, occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS decisions_org_trace_occurred_id_idx
    ON decisions (org_id, trace_id, occurred_at DESC, id DESC);

DROP INDEX IF EXISTS decisions_org_occurred_idx;
DROP INDEX IF EXISTS decisions_org_agent_idx;
DROP INDEX IF EXISTS decisions_org_status_idx;
DROP INDEX IF EXISTS decisions_org_trace_idx;

-- Ordered probes for search across traces and agents, plus lookup support for
-- the existing trace timeline queries.
CREATE INDEX IF NOT EXISTS traces_org_started_trace_idx
    ON traces (org_id, started_at DESC, trace_id DESC);

DROP INDEX IF EXISTS traces_org_started_idx;

CREATE INDEX IF NOT EXISTS agents_org_created_id_idx
    ON agents (org_id, created_at DESC, id DESC);
