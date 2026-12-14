from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path


def archive_raw(
    conn: sqlite3.Connection,
    raw_dir: Path,
    raw_bytes: bytes,
    source_id: str,
    url: str,
    http_status: int,
    retrieved_ts: str,
    content_type: str = "application/json",
) -> str:
    sha = hashlib.sha256(raw_bytes).hexdigest()
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / sha).write_bytes(raw_bytes)
    conn.execute(
        "INSERT OR IGNORE INTO raw_payloads "
        "(raw_payload_hash, source_id, source_url, http_status, retrieved_timestamp, content_type, byte_length, archive_path) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (sha, source_id, url, http_status, retrieved_ts, content_type, len(raw_bytes), f"raw/{sha}"),
    )
    return sha
