CREATE TABLE IF NOT EXISTS input_registry (
    input_id          TEXT PRIMARY KEY,
    input_name        TEXT NOT NULL,
    target_contracts  TEXT NOT NULL,
    source_name       TEXT NOT NULL,
    source_url        TEXT NOT NULL,
    required_fields   TEXT NOT NULL,
    created_at_utc    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_artifacts (
    artifact_id       TEXT PRIMARY KEY,
    input_id          TEXT NOT NULL,
    source_url        TEXT NOT NULL,
    retrieved_at      TEXT NOT NULL,
    published_at      TEXT,
    available_at      TEXT,
    sha256            TEXT NOT NULL UNIQUE,
    local_path        TEXT NOT NULL,
    http_status       INTEGER,
    content_type      TEXT,
    byte_size         INTEGER,
    headers_json      TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS source_observations (
    obs_id            TEXT PRIMARY KEY,
    artifact_id       TEXT REFERENCES raw_artifacts(artifact_id),
    input_id          TEXT NOT NULL,
    metric_name       TEXT NOT NULL,
    entity_key        TEXT,
    delivery_period   TEXT,
    period_start      TEXT,
    period_end        TEXT,
    value_numeric     REAL,
    value_text        TEXT,
    unit              TEXT,
    published_at      TEXT,
    available_at      TEXT NOT NULL,
    retrieved_at      TEXT NOT NULL,
    source_id         TEXT,
    source_url        TEXT,
    quality_flags     TEXT NOT NULL DEFAULT '[]',
    lineage_json      TEXT NOT NULL DEFAULT '{}',
    UNIQUE (input_id, metric_name, entity_key, delivery_period, available_at)
);

CREATE TABLE IF NOT EXISTS access_constraints (
    constraint_id     TEXT PRIMARY KEY,
    input_id          TEXT NOT NULL,
    source_url        TEXT NOT NULL,
    attempted_at      TEXT NOT NULL,
    error_code        TEXT NOT NULL,
    detail            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contract_valuations (
    val_id                  TEXT PRIMARY KEY,
    contract_root           TEXT NOT NULL,
    contract_month          TEXT NOT NULL,
    calc_timestamp          TEXT NOT NULL,
    fundamental_price       REAL,
    market_settle_price     REAL,
    basis_spread            REAL,
    unit                    TEXT NOT NULL,
    lineage_json            TEXT NOT NULL,
    as_of_utc               TEXT NOT NULL,
    regime                  TEXT NOT NULL,
    alpha_spread_mmbtu      REAL,
    sensitivity_10pct_freight REAL,
    missing_inputs          TEXT NOT NULL DEFAULT '[]',
    solver_version          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revision_events (
    revision_id       TEXT PRIMARY KEY,
    obs_id            TEXT NOT NULL,
    input_id          TEXT NOT NULL,
    metric_name       TEXT NOT NULL,
    entity_key        TEXT,
    delivery_period   TEXT,
    prior_value       REAL,
    revised_value     REAL,
    prior_available_at TEXT,
    revised_available_at TEXT,
    detected_at       TEXT NOT NULL,
    detail            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collector_runs (
    run_id            TEXT PRIMARY KEY,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    as_of_utc         TEXT NOT NULL,
    status            TEXT NOT NULL,
    inputs_attempted  INTEGER NOT NULL DEFAULT 0,
    inputs_ok         INTEGER NOT NULL DEFAULT 0,
    inputs_constrained INTEGER NOT NULL DEFAULT 0,
    observations      INTEGER NOT NULL DEFAULT 0,
    artifacts         INTEGER NOT NULL DEFAULT 0,
    detail            TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    event_id          TEXT PRIMARY KEY,
    trace_id          TEXT NOT NULL,
    item_id           TEXT NOT NULL,
    item_name         TEXT NOT NULL,
    category          TEXT NOT NULL,
    status            TEXT NOT NULL,
    value_numeric     REAL,
    value_text        TEXT,
    unit              TEXT,
    captured_at       TEXT NOT NULL,
    detail            TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS llm_usage (
    usage_id          TEXT PRIMARY KEY,
    trace_id          TEXT NOT NULL,
    model             TEXT NOT NULL,
    called_at         TEXT NOT NULL,
    month_key         TEXT NOT NULL,
    prompt_tokens     INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    total_tokens      INTEGER NOT NULL,
    neurons           REAL NOT NULL,
    cost_usd          REAL NOT NULL,
    latency_ms        REAL NOT NULL,
    cache_hit         INTEGER NOT NULL DEFAULT 0,
    finish_reason     TEXT,
    detail            TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS semantic_cache (
    cache_key         TEXT PRIMARY KEY,
    cache_kind        TEXT NOT NULL,
    metric_id         TEXT NOT NULL,
    timestamp_bucket  TEXT NOT NULL,
    payload_json      TEXT NOT NULL,
    model             TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    hit_count         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS knowledge_docs (
    doc_id            TEXT PRIMARY KEY,
    title             TEXT NOT NULL,
    source_doc        TEXT NOT NULL,
    section           TEXT NOT NULL,
    body              TEXT NOT NULL,
    sha256            TEXT NOT NULL,
    indexed_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    chunk_id          TEXT PRIMARY KEY,
    doc_id            TEXT NOT NULL REFERENCES knowledge_docs(doc_id),
    chunk_index       INTEGER NOT NULL,
    text              TEXT NOT NULL,
    embedding         BLOB,
    embedding_model   TEXT NOT NULL,
    dim               INTEGER NOT NULL,
    token_count       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_edges (
    edge_id           TEXT PRIMARY KEY,
    source_node       TEXT NOT NULL,
    relation          TEXT NOT NULL,
    target_node       TEXT NOT NULL,
    weight            REAL NOT NULL DEFAULT 1.0,
    source_doc        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reference_anchors (
    anchor_id         TEXT PRIMARY KEY,
    contract_root     TEXT NOT NULL,
    contract_month    TEXT NOT NULL,
    metric_name       TEXT NOT NULL,
    value_numeric     REAL NOT NULL,
    unit              TEXT NOT NULL,
    source_doc        TEXT NOT NULL,
    source_url        TEXT NOT NULL,
    available_at      TEXT NOT NULL,
    detail            TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS chat_messages (
    message_id        TEXT PRIMARY KEY,
    trace_id          TEXT NOT NULL,
    role              TEXT NOT NULL,
    content           TEXT NOT NULL,
    citations_json    TEXT NOT NULL DEFAULT '[]',
    created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_metric_available
    ON source_observations (metric_name, available_at DESC);
CREATE INDEX IF NOT EXISTS idx_obs_input_available
    ON source_observations (input_id, available_at DESC);
CREATE INDEX IF NOT EXISTS idx_obs_period
    ON source_observations (metric_name, entity_key, period_end);
CREATE INDEX IF NOT EXISTS idx_artifacts_input
    ON raw_artifacts (input_id, retrieved_at DESC);
CREATE INDEX IF NOT EXISTS idx_constraints_input
    ON access_constraints (input_id, attempted_at DESC);
CREATE INDEX IF NOT EXISTS idx_valuations_root
    ON contract_valuations (contract_root, contract_month, calc_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_trace
    ON telemetry_events (trace_id, item_id);
CREATE INDEX IF NOT EXISTS idx_usage_month
    ON llm_usage (month_key, called_at DESC);
CREATE INDEX IF NOT EXISTS idx_cache_bucket
    ON semantic_cache (metric_id, timestamp_bucket);
CREATE INDEX IF NOT EXISTS idx_chunks_doc
    ON knowledge_chunks (doc_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_reference_lookup
    ON reference_anchors (contract_root, contract_month, metric_name);
