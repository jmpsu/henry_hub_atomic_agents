from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BASE_DIR / "data" / "lng_pit_fundamentals.db"
EVIDENCE_DIR = BASE_DIR / "artifacts" / "raw_evidence"
MIGRATION_PATH = BASE_DIR / "migrations" / "0008_init_pit_tables.sql"

NAMESPACE = uuid.UUID("6f1d7d1e-4a5b-4f4e-9f6a-2f6a7c8d9e10")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            return text
        if "+" in text or text.endswith("00:00"):
            try:
                return datetime.fromisoformat(text).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                return text
        return text + "Z" if "T" in text else text
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or os.environ.get("LNG_PIT_DB") or DEFAULT_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -65536")
    conn.execute("PRAGMA mmap_size = 268435456")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def repair_spec_provenance(conn: sqlite3.Connection) -> None:
    """Correct legacy rows that labelled the local requirements file as a live 200 response."""
    spec_path = BASE_DIR / "PROJECT_REQUIREMENTS.md"
    if not spec_path.exists():
        return
    live_url = "https://markets.joeysvault.app/spec/PROJECT_REQUIREMENTS.md"
    digest = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    local_url = spec_path.as_uri()
    row = conn.execute(
        "SELECT artifact_id FROM raw_artifacts WHERE sha256 = ? AND source_url = ?", (digest, live_url)
    ).fetchone()
    if row is None:
        return
    with conn:
        conn.execute(
            "UPDATE raw_artifacts SET source_url = ?, http_status = NULL WHERE artifact_id = ?",
            (local_url, row["artifact_id"]),
        )
        conn.execute(
            "UPDATE source_observations SET source_url = ? WHERE artifact_id = ?",
            (local_url, row["artifact_id"]),
        )
        conn.execute("UPDATE reference_anchors SET source_url = ? WHERE source_url = ?", (local_url, live_url))


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version TEXT PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)"
    )
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    version = MIGRATION_PATH.name.split("_", 1)[0]
    row = conn.execute("SELECT checksum FROM schema_migrations WHERE version = ?", (version,)).fetchone()
    if row is None:
        with conn:
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at, checksum) VALUES (?, ?, ?, ?)",
                (version, MIGRATION_PATH.name, utc_now(), checksum),
            )
    elif row["checksum"] != checksum:
        raise RuntimeError(f"migration checksum drift for {MIGRATION_PATH.name}")
    conn.execute(
        "CREATE VIEW IF NOT EXISTS energy_market_intelligence AS "
        "SELECT c.chunk_id, c.doc_id, c.chunk_index, c.text, c.embedding, c.embedding_model, "
        "c.dim, c.token_count, d.title, d.source_doc, d.section, d.sha256, d.indexed_at "
        "FROM knowledge_chunks c JOIN knowledge_docs d ON d.doc_id = c.doc_id"
    )
    repair_spec_provenance(conn)
    conn.commit()


def _artifact_id(sha256: str) -> str:
    return "art_" + uuid.uuid5(NAMESPACE, sha256).hex


def _observation_id(
    input_id: str,
    metric_name: str,
    entity_key: str | None,
    delivery_period: str | None,
    available_at: str,
    value_numeric: float | None,
    value_text: str | None,
) -> str:
    key = "|".join(
        [
            input_id,
            metric_name,
            entity_key or "",
            delivery_period or "",
            available_at,
            "" if value_numeric is None else f"{value_numeric:.10g}",
            value_text or "",
        ]
    )
    return "obs_" + uuid.uuid5(NAMESPACE, key).hex


def _extension(source_url: str, content_type: str | None) -> str:
    guessed = mimetypes.guess_extension((content_type or "").split(";")[0].strip()) or ""
    if guessed in {".txt", ".html", ".json", ".csv", ".pdf", ".zip", ".xml"}:
        return guessed
    path = source_url.split("?", 1)[0]
    suffix = Path(path).suffix.lower()
    if suffix in {".txt", ".html", ".htm", ".json", ".csv", ".pdf", ".zip", ".xml"}:
        return ".html" if suffix == ".htm" else suffix
    return ".bin"


def archive_bytes(
    conn: sqlite3.Connection,
    *,
    input_id: str,
    source_url: str,
    content: bytes,
    content_type: str | None = None,
    published_at: str | None = None,
    available_at: str | None = None,
    http_status: int | None = 200,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    sha256 = hashlib.sha256(content).hexdigest()
    existing = conn.execute(
        "SELECT artifact_id, local_path, sha256 FROM raw_artifacts WHERE sha256 = ?", (sha256,)
    ).fetchone()
    if existing:
        return dict(existing)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    directory = EVIDENCE_DIR / input_id
    directory.mkdir(parents=True, exist_ok=True)
    local_path = directory / f"{stamp}_{sha256[:12]}{_extension(source_url, content_type)}"
    local_path.write_bytes(content)
    artifact_id = _artifact_id(sha256)
    retrieved_at = utc_now()
    with conn:
        conn.execute(
            "INSERT INTO raw_artifacts (artifact_id, input_id, source_url, retrieved_at, published_at,"
            " available_at, sha256, local_path, http_status, content_type, byte_size, headers_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                artifact_id,
                input_id,
                source_url,
                retrieved_at,
                to_utc(published_at),
                to_utc(available_at) or retrieved_at,
                sha256,
                str(local_path.relative_to(BASE_DIR)),
                http_status,
                content_type,
                len(content),
                json.dumps(headers or {}, sort_keys=True),
            ),
        )
    return {"artifact_id": artifact_id, "local_path": str(local_path), "sha256": sha256}


def record_observation(
    conn: sqlite3.Connection,
    *,
    input_id: str,
    metric_name: str,
    value_numeric: float | None = None,
    value_text: str | None = None,
    unit: str,
    entity_key: str | None = None,
    delivery_period: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    published_at: str | None = None,
    available_at: str | None = None,
    retrieved_at: str | None = None,
    source_id: str | None = None,
    source_url: str | None = None,
    artifact_id: str | None = None,
    quality_flags: Iterable[str] = (),
    lineage: dict[str, Any] | None = None,
) -> str | None:
    available = to_utc(available_at) or utc_now()
    retrieved = to_utc(retrieved_at) or utc_now()
    published = to_utc(published_at)
    flags = set(quality_flags)
    if published is None:
        published = available
        flags.add("PUBLISHED_AT_DERIVED_FROM_AVAILABLE")
    period_end_norm = to_utc(period_end)
    obs_id = _observation_id(
        input_id, metric_name, entity_key, delivery_period, available, value_numeric, value_text
    )
    prior = conn.execute(
        "SELECT obs_id, value_numeric, available_at FROM source_observations"
        " WHERE input_id = ? AND metric_name = ? AND COALESCE(entity_key, '') = COALESCE(?, '')"
        " AND COALESCE(delivery_period, '') = COALESCE(?, '') AND available_at < ?"
        " ORDER BY available_at DESC LIMIT 1",
        (input_id, metric_name, entity_key, delivery_period, available),
    ).fetchone()
    with conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO source_observations (obs_id, artifact_id, input_id, metric_name,"
            " entity_key, delivery_period, period_start, period_end, value_numeric, value_text, unit,"
            " published_at, available_at, retrieved_at, source_id, source_url, quality_flags, lineage_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                obs_id,
                artifact_id,
                input_id,
                metric_name,
                entity_key,
                delivery_period,
                to_utc(period_start),
                period_end_norm,
                value_numeric,
                value_text,
                unit,
                published,
                available,
                retrieved,
                source_id,
                source_url,
                json.dumps(sorted(flags)),
                json.dumps(lineage or {}, sort_keys=True),
            ),
        )
        if cursor.rowcount == 0:
            return None
        if prior and prior["value_numeric"] is not None and value_numeric is not None:
            if abs(float(prior["value_numeric"]) - float(value_numeric)) > 1e-12:
                conn.execute(
                    "INSERT INTO revision_events (revision_id, obs_id, input_id, metric_name, entity_key,"
                    " delivery_period, prior_value, revised_value, prior_available_at, revised_available_at,"
                    " detected_at, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "rev_" + uuid.uuid4().hex,
                        obs_id,
                        input_id,
                        metric_name,
                        entity_key,
                        delivery_period,
                        float(prior["value_numeric"]),
                        float(value_numeric),
                        prior["available_at"],
                        available,
                        utc_now(),
                        json.dumps(
                            {"prior_obs_id": prior["obs_id"], "source_url": source_url}, sort_keys=True
                        ),
                    ),
                )
    return obs_id


def record_constraint(
    conn: sqlite3.Connection,
    *,
    input_id: str,
    source_url: str,
    error_code: str,
    detail: str,
    attempted_at: str | None = None,
) -> str:
    constraint_id = "con_" + uuid.uuid5(
        NAMESPACE, f"{input_id}|{source_url}|{error_code}|{attempted_at or ''}|{detail}"
    ).hex
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO access_constraints (constraint_id, input_id, source_url, attempted_at,"
            " error_code, detail) VALUES (?, ?, ?, ?, ?, ?)",
            (constraint_id, input_id, source_url, to_utc(attempted_at) or utc_now(), error_code, detail),
        )
    return constraint_id


def pit_latest(
    conn: sqlite3.Connection,
    metric_name: str,
    as_of_utc: str,
    *,
    entity_key: str | None = None,
    require_period_before_as_of: bool = False,
) -> dict[str, Any] | None:
    as_of = to_utc(as_of_utc) or utc_now()
    sql = [
        "SELECT * FROM source_observations WHERE metric_name = ? AND available_at <= ?",
    ]
    params: list[Any] = [metric_name, as_of]
    if entity_key is not None:
        sql.append("AND entity_key = ?")
        params.append(entity_key)
    if require_period_before_as_of:
        # Physical actuals may only use a delivery period that had already ended at the PIT cutoff.
        sql.append("AND (period_end IS NULL OR period_end <= ?)")
        params.append(as_of)
    sql.append("ORDER BY available_at DESC, retrieved_at DESC, obs_id DESC LIMIT 1")
    row = conn.execute(" ".join(sql), params).fetchone()
    return dict(row) if row else None


def pit_series(
    conn: sqlite3.Connection,
    metric_name: str,
    as_of_utc: str,
    *,
    entity_key: str | None = None,
    require_period_before_as_of: bool = False,
) -> list[dict[str, Any]]:
    as_of = to_utc(as_of_utc) or utc_now()
    sql = ["SELECT * FROM source_observations WHERE metric_name = ? AND available_at <= ?"]
    params: list[Any] = [metric_name, as_of]
    if entity_key is not None:
        sql.append("AND entity_key = ?")
        params.append(entity_key)
    if require_period_before_as_of:
        sql.append("AND (period_end IS NULL OR period_end <= ?)")
        params.append(as_of)
    sql.append("ORDER BY available_at ASC, obs_id ASC")
    return [dict(row) for row in conn.execute(" ".join(sql), params)]


def seed_input_registry(conn: sqlite3.Connection) -> None:
    from pipeline.registry import INPUTS

    with conn:
        for item in INPUTS:
            conn.execute(
                "INSERT OR REPLACE INTO input_registry (input_id, input_name, target_contracts,"
                " source_name, source_url, required_fields, created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    item.input_id,
                    item.name,
                    ",".join(item.target_contracts),
                    item.source_name,
                    item.source_url,
                    ",".join(item.required_fields),
                    utc_now(),
                ),
            )


def seed_reference_anchors(conn: sqlite3.Connection) -> int:
    from engine.contracts import REFERENCE_ANCHORS, SPEC_LOCAL_URL

    spec_path = BASE_DIR / "PROJECT_REQUIREMENTS.md"
    spec_artifact = archive_bytes(
        conn,
        input_id="INP-14",
        source_url=SPEC_LOCAL_URL,
        content=spec_path.read_bytes(),
        content_type="text/markdown",
        published_at=REFERENCE_ANCHORS[0].available_at,
        available_at=REFERENCE_ANCHORS[0].available_at,
        http_status=None,
    )
    inserted = 0
    for anchor in REFERENCE_ANCHORS:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO reference_anchors (anchor_id, contract_root, contract_month,"
                " metric_name, value_numeric, unit, source_doc, source_url, available_at, detail)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    anchor.anchor_id,
                    anchor.contract_root,
                    anchor.contract_month,
                    anchor.metric_name,
                    anchor.value_numeric,
                    anchor.unit,
                    anchor.source_doc,
                    SPEC_LOCAL_URL,
                    anchor.available_at,
                    json.dumps(anchor.detail, sort_keys=True),
                ),
            )
        obs_id = record_observation(
            conn,
            input_id=anchor.input_id,
            metric_name=anchor.metric_name,
            value_numeric=anchor.value_numeric,
            unit=anchor.unit,
            entity_key=anchor.contract_root,
            delivery_period=anchor.contract_month,
            period_end=anchor.period_end,
            published_at=anchor.available_at,
            available_at=anchor.available_at,
            artifact_id=spec_artifact["artifact_id"],
            source_id="SPEC_REFERENCE",
            source_url=SPEC_LOCAL_URL,
            quality_flags=("SPEC_REFERENCE", "PROJECT_SPEC"),
            lineage={"source_doc": anchor.source_doc, **anchor.detail},
        )
        inserted += 1 if obs_id else 0
    with conn:
        conn.execute(
            "UPDATE source_observations SET artifact_id = ?, source_url = ?, quality_flags = ?"
            " WHERE source_id = 'SPEC_REFERENCE'",
            (spec_artifact["artifact_id"], SPEC_LOCAL_URL, json.dumps(["PROJECT_SPEC", "SPEC_REFERENCE"])),
        )
    return inserted


def insert_valuation(conn: sqlite3.Connection, valuation: dict[str, Any]) -> str:
    val_id = "val_" + uuid.uuid5(
        NAMESPACE,
        f"{valuation['contract_root']}|{valuation['contract_month']}|{valuation['as_of_utc']}",
    ).hex
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO contract_valuations (val_id, contract_root, contract_month,"
            " calc_timestamp, fundamental_price, market_settle_price, basis_spread, unit, lineage_json,"
            " as_of_utc, regime, alpha_spread_mmbtu, sensitivity_10pct_freight, missing_inputs, solver_version)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                val_id,
                valuation["contract_root"],
                valuation["contract_month"],
                valuation["calc_timestamp"],
                valuation.get("fundamental_price"),
                valuation.get("market_settle_price"),
                valuation.get("basis_spread"),
                valuation["unit"],
                json.dumps(valuation.get("lineage", {}), sort_keys=True),
                valuation["as_of_utc"],
                valuation["regime"],
                valuation.get("alpha_spread_mmbtu"),
                valuation.get("sensitivity_10pct_freight"),
                json.dumps(valuation.get("missing_inputs", [])),
                valuation["solver_version"],
            ),
        )
    return val_id


def latest_valuation(
    conn: sqlite3.Connection, contract_root: str, contract_month: str, as_of_utc: str
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM contract_valuations WHERE contract_root = ? AND contract_month = ?"
        " AND as_of_utc <= ? ORDER BY calc_timestamp DESC LIMIT 1",
        (contract_root, contract_month, to_utc(as_of_utc)),
    ).fetchone()
    return dict(row) if row else None


def start_collector_run(conn: sqlite3.Connection, *, as_of_utc: str) -> str:
    run_id = "run_" + uuid.uuid4().hex
    with conn:
        conn.execute(
            "INSERT INTO collector_runs (run_id, started_at, as_of_utc, status) VALUES (?, ?, ?, ?)",
            (run_id, utc_now(), to_utc(as_of_utc) or utc_now(), "running"),
        )
    return run_id


def finish_collector_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    status: str,
    inputs_attempted: int,
    inputs_ok: int,
    inputs_constrained: int,
    observations: int,
    artifacts: int,
    detail: dict[str, Any] | None = None,
) -> None:
    with conn:
        conn.execute(
            "UPDATE collector_runs SET finished_at = ?, status = ?, inputs_attempted = ?, inputs_ok = ?,"
            " inputs_constrained = ?, observations = ?, artifacts = ?, detail = ? WHERE run_id = ?",
            (
                utc_now(),
                status,
                inputs_attempted,
                inputs_ok,
                inputs_constrained,
                observations,
                artifacts,
                json.dumps(detail or {}, sort_keys=True),
                run_id,
            ),
        )


def record_usage(
    conn: sqlite3.Connection,
    *,
    trace_id: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    neurons: float,
    cost_usd: float,
    latency_ms: float,
    cache_hit: bool = False,
    finish_reason: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    called_at = utc_now()
    with conn:
        conn.execute(
            "INSERT INTO llm_usage (usage_id, trace_id, model, called_at, month_key, prompt_tokens,"
            " completion_tokens, total_tokens, neurons, cost_usd, latency_ms, cache_hit, finish_reason, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "use_" + uuid.uuid4().hex,
                trace_id,
                model,
                called_at,
                called_at[:7],
                prompt_tokens,
                completion_tokens,
                prompt_tokens + completion_tokens,
                neurons,
                cost_usd,
                latency_ms,
                1 if cache_hit else 0,
                finish_reason,
                json.dumps(detail or {}, sort_keys=True),
            ),
        )


def month_cost(conn: sqlite3.Connection, month_key: str) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0.0) AS total FROM llm_usage WHERE month_key = ?", (month_key,)
    ).fetchone()
    return float(row["total"])


def cache_get(
    conn: sqlite3.Connection, cache_key: str, *, record_hit: bool = True
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT payload_json, expires_at FROM semantic_cache WHERE cache_key = ?", (cache_key,)
    ).fetchone()
    if not row:
        return None
    if row["expires_at"] < utc_now():
        return None
    if record_hit:
        with conn:
            conn.execute(
                "UPDATE semantic_cache SET hit_count = hit_count + 1 WHERE cache_key = ?",
                (cache_key,),
            )
    return json.loads(row["payload_json"])


def cache_put(
    conn: sqlite3.Connection,
    *,
    cache_key: str,
    cache_kind: str,
    metric_id: str,
    timestamp_bucket: str,
    payload: dict[str, Any],
    model: str,
    ttl_seconds: int = 86400,
) -> None:
    created = datetime.now(timezone.utc)
    expires = datetime.fromtimestamp(created.timestamp() + ttl_seconds, timezone.utc)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO semantic_cache (cache_key, cache_kind, metric_id, timestamp_bucket,"
            " payload_json, model, created_at, expires_at, hit_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (
                cache_key,
                cache_kind,
                metric_id,
                timestamp_bucket,
                json.dumps(payload, sort_keys=True),
                model,
                created.strftime("%Y-%m-%dT%H:%M:%SZ"),
                expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )


def record_telemetry(
    conn: sqlite3.Connection,
    *,
    trace_id: str,
    item_id: str,
    item_name: str,
    category: str,
    status: str,
    value_numeric: float | None = None,
    value_text: str | None = None,
    unit: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO telemetry_events (event_id, trace_id, item_id, item_name, category, status,"
            " value_numeric, value_text, unit, captured_at, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "tel_" + uuid.uuid4().hex,
                trace_id,
                item_id,
                item_name,
                category,
                status,
                value_numeric,
                value_text,
                unit,
                utc_now(),
                json.dumps(detail or {}, sort_keys=True),
            ),
        )


def upsert_doc(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    title: str,
    source_doc: str,
    section: str,
    body: str,
    sha256: str,
) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO knowledge_docs (doc_id, title, source_doc, section, body, sha256, indexed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (doc_id, title, source_doc, section, body, sha256, utc_now()),
        )


def insert_chunk(
    conn: sqlite3.Connection,
    *,
    chunk_id: str,
    doc_id: str,
    chunk_index: int,
    text: str,
    embedding: bytes | None,
    embedding_model: str,
    dim: int,
    token_count: int,
) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO knowledge_chunks (chunk_id, doc_id, chunk_index, text, embedding,"
            " embedding_model, dim, token_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (chunk_id, doc_id, chunk_index, text, embedding, embedding_model, dim, token_count),
        )


def insert_edge(
    conn: sqlite3.Connection,
    *,
    source_node: str,
    relation: str,
    target_node: str,
    weight: float,
    source_doc: str,
) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO knowledge_edges (edge_id, source_node, relation, target_node, weight, source_doc)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                "edge_" + uuid.uuid5(NAMESPACE, f"{source_node}|{relation}|{target_node}").hex,
                source_node,
                relation,
                target_node,
                weight,
                source_doc,
            ),
        )


def record_chat(
    conn: sqlite3.Connection,
    *,
    trace_id: str,
    role: str,
    content: str,
    citations: list[dict[str, Any]] | None = None,
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO chat_messages (message_id, trace_id, role, content, citations_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                "msg_" + uuid.uuid4().hex,
                trace_id,
                role,
                content,
                json.dumps(citations or [], sort_keys=True),
                utc_now(),
            ),
        )
