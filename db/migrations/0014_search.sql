-- Full-text search over redacted projections (DESIGN §4.2, §9.10).
--
-- Only redacted, non-payload text is indexed: decision summaries/types/outcomes,
-- trace names and agent names/versions. Encrypted payloads are never searchable;
-- this is lexical FTS, not semantic search.

CREATE INDEX IF NOT EXISTS decisions_search_fts_idx
    ON decisions USING gin (
        to_tsvector(
            'english',
            coalesce(summary, '') || ' ' || decision_type || ' ' || coalesce(outcome, '')
        )
    );

CREATE INDEX IF NOT EXISTS traces_search_fts_idx
    ON traces USING gin (to_tsvector('english', coalesce(name, '')));

CREATE INDEX IF NOT EXISTS agents_search_fts_idx
    ON agents USING gin (to_tsvector('english', name || ' ' || version));
