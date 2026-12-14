"""Local deterministic vector knowledge base for LNG market evidence."""

from __future__ import annotations

import hashlib
import json
import math
import multiprocessing
import os
import re
import struct
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Iterable

from db import store
from engine.contracts import CONTRACTS

BASE_DIR = Path(__file__).resolve().parents[1]
SPEC_PATH = BASE_DIR / "PROJECT_REQUIREMENTS.md"
DOMAIN_DIR = BASE_DIR / "knowledge"
EMBEDDING_MODEL = "local-hash-tfidf-v1"
DIM = 384
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in",
    "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were",
    "will", "with", "not", "must", "all", "any", "each", "into", "than", "then",
}
TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")


def _tokens(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


def embed(text: str) -> list[float]:
    counts: dict[str, int] = {}
    for token in _tokens(text):
        counts[token] = counts.get(token, 0) + 1
    vector = [0.0] * DIM
    for token, count in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def _pack(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack(blob: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


def _chunk_text(text: str, size: int = 1200, overlap: int = 160) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = text.rfind(". ", start, end)
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return [c for c in chunks if c]


def _section_docs() -> list[dict[str, str]]:
    text = SPEC_PATH.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^##\s+", text)
    docs: list[dict[str, str]] = []
    seen_sections: dict[str, int] = {}
    for part in parts[1:]:
        lines = part.splitlines()
        title = lines[0].strip()
        body = "\n".join(lines[1:]).strip()
        if not body:
            continue
        section_key = title.split(".")[0].strip().lower()
        seen_sections[section_key] = seen_sections.get(section_key, 0) + 1
        occurrence = seen_sections[section_key]
        suffix = "" if occurrence == 1 else f"-{occurrence}"
        docs.append(
            {
                "title": title,
                "source_doc": f"PROJECT_REQUIREMENTS.md#{section_key}{suffix}",
                "section": title,
                "body": body,
            }
        )
    docs.append(
        {
            "title": "Ten mandatory forward contracts",
            "source_doc": "engine/contracts.py#CONTRACTS",
            "section": "Contract registry",
            "body": "\n".join(
                f"{c.root} {c.name} {c.contract_month}/{c.winter_month} unit={c.unit} "
                f"metric={c.market_metric} entity={c.market_entity} delivery={c.delivery_point}"
                for c in CONTRACTS.values()
            ),
        }
    )
    docs.append(
        {
            "title": "Bottom-up cargo and freight identity",
            "source_doc": "engine/reconcile_10_contracts.py#VALUATION_IDENTITY",
            "section": "Valuation identity",
            "body": (
                "cargo_mmbtu = round(cargo_nominal_m3 * cargo_max_loading_pct * lng_mmbtu_per_m3); "
                "feedgas_mmbtu = round(cargo_mmbtu * feedgas_multiplier / 100) * 100; "
                "fob_usgc_unit = feedgas_multiplier * hh_forward_usd_mmbtu + tolling_usd_mmbtu; "
                "delivered_mmbtu = cargo_mmbtu * (1 - bog_rate_per_day) ** voyage_days_laden; "
                "bog_lost = cargo_mmbtu - delivered_mmbtu; "
                "total_freight = charter + bunker + canal + port + bog_lost * fob_usgc_unit; "
                "freight_unit = total_freight / delivered_mmbtu; "
                "des_japan_unit = fob_usgc_unit + freight_unit."
            ),
        }
    )
    if DOMAIN_DIR.exists():
        for path in sorted(DOMAIN_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for part in re.split(r"(?m)^##\s+", text)[1:]:
                lines = part.splitlines()
                title = lines[0].strip()
                body = "\n".join(lines[1:]).strip()
                if body:
                    docs.append(
                        {
                            "title": title,
                            "source_doc": f"knowledge/{path.name}#{title.lower().replace(' ', '-')}",
                            "section": title,
                            "body": body,
                        }
                    )
    return docs


def seed_knowledge(conn: Any) -> dict[str, int]:
    docs = _section_docs()
    chunks = 0
    edges = 0
    for doc in docs:
        digest = hashlib.sha256(doc["body"].encode("utf-8")).hexdigest()
        doc_id = "doc_" + hashlib.sha256(doc["source_doc"].encode("utf-8")).hexdigest()[:20]
        store.upsert_doc(
            conn,
            doc_id=doc_id,
            title=doc["title"],
            source_doc=doc["source_doc"],
            section=doc["section"],
            body=doc["body"],
            sha256=digest,
        )
        conn.execute("DELETE FROM knowledge_chunks WHERE doc_id = ?", (doc_id,))
        for index, chunk in enumerate(_chunk_text(doc["body"])):
            vector = embed(chunk)
            store.insert_chunk(
                conn,
                chunk_id="chk_" + hashlib.sha256(f"{doc_id}|{index}".encode("utf-8")).hexdigest()[:24],
                doc_id=doc_id,
                chunk_index=index,
                text=chunk,
                embedding=_pack(vector),
                embedding_model=EMBEDDING_MODEL,
                dim=DIM,
                token_count=len(_tokens(chunk)),
            )
            chunks += 1
    for contract in CONTRACTS.values():
        for metric in ("hh_forward_usd_mmbtu", contract.market_metric, "freight_unit", "cargo_mmbtu"):
            store.insert_edge(
                conn,
                source_node=f"contract:{contract.root}",
                relation="depends_on",
                target_node=f"metric:{metric}",
                weight=1.0,
                source_doc="engine/contracts.py#CONTRACTS",
            )
            edges += 1
        store.insert_edge(
            conn,
            source_node=f"contract:{contract.root}",
            relation="settles_at",
            target_node=f"venue:{contract.delivery_point}",
            weight=1.0,
            source_doc="engine/contracts.py#CONTRACTS",
        )
        edges += 1
    return {"docs": len(docs), "chunks": chunks, "edges": edges}


def _chunk_rows(conn: Any) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in conn.execute(
            "SELECT chunk_id, doc_id, chunk_index, text, embedding, embedding_model,"
            " title, source_doc, section FROM energy_market_intelligence"
        ).fetchall()
    ]


def _score_rows(query: str, rows: Iterable[Any], top_k: int) -> list[dict[str, Any]]:
    query_vector = embed(query)
    scored: list[dict[str, Any]] = []
    for row in rows:
        if not row["embedding"]:
            continue
        vector = _unpack(row["embedding"])
        score = sum(a * b for a, b in zip(query_vector, vector))
        scored.append(
            {
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "chunk_index": row["chunk_index"],
                "title": row["title"],
                "section": row["section"],
                "source_doc": row["source_doc"],
                "text": row["text"],
                "score": round(score, 6),
                "embedding_model": row["embedding_model"],
            }
        )
    scored.sort(key=lambda r: (-r["score"], r["source_doc"], r["chunk_index"]))
    return scored[:top_k]


def retrieve(conn: Any, query: str, top_k: int = 8) -> list[dict[str, Any]]:
    return _score_rows(query, _chunk_rows(conn), top_k)


def graph(conn: Any, limit: int = 80) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT source_node, relation, target_node, weight, source_doc FROM knowledge_edges"
        " ORDER BY source_node, relation, target_node LIMIT ?",
        (limit,),
    ).fetchall()
    nodes = sorted({r["source_node"] for r in rows} | {r["target_node"] for r in rows})
    return {
        "nodes": [{"id": n, "kind": n.split(":", 1)[0]} for n in nodes],
        "edges": [dict(r) for r in rows],
    }


def cite(chunk: dict[str, Any]) -> dict[str, Any]:
    return {
        "vector_source_doc": chunk["source_doc"],
        "title": chunk["title"],
        "section": chunk["section"],
        "chunk_id": chunk["chunk_id"],
        "score": chunk["score"],
        "excerpt": chunk["text"][:320],
    }


def evidence_context(conn: Any, query: str, top_k: int = 6) -> dict[str, Any]:
    chunks = retrieve(conn, query, top_k)
    return {
        "query": query,
        "chunks": chunks,
        "citations": [cite(c) for c in chunks],
        "context_sha256": hashlib.sha256(
            json.dumps([c["chunk_id"] for c in chunks], sort_keys=True).encode("utf-8")
        ).hexdigest(),
    }


def _score_task(payload: tuple[str, list[dict[str, Any]], int]) -> tuple[str, list[dict[str, Any]]]:
    query, rows, per_query = payload
    return query, _score_rows(query, rows, per_query)


def evidence_context_many(
    conn: Any,
    queries: Iterable[str],
    top_k: int = 6,
    per_query: int = 3,
    workers: int = 4,
) -> dict[str, Any]:
    query_list = list(queries)
    rows = _chunk_rows(conn)
    payloads = [(query, rows, per_query) for query in query_list]
    if len(payloads) <= 1 or workers <= 1:
        scored = [_score_task(payload) for payload in payloads]
    else:
        with ProcessPoolExecutor(
            max_workers=max(1, min(workers, len(payloads), os.cpu_count() or 1)),
            mp_context=multiprocessing.get_context("forkserver"),
        ) as pool:
            scored = list(pool.map(_score_task, payloads))
    merged: dict[str, dict[str, Any]] = {}
    for _, chunks in scored:
        for chunk in chunks:
            current = merged.get(chunk["chunk_id"])
            if current is None or chunk["score"] > current["score"]:
                merged[chunk["chunk_id"]] = chunk
    ordered = sorted(
        merged.values(), key=lambda r: (-r["score"], r["source_doc"], r["chunk_index"])
    )[:top_k]
    return {
        "query": query_list[0] if query_list else "",
        "queries": query_list,
        "chunks": ordered,
        "citations": [cite(c) for c in ordered],
        "context_sha256": hashlib.sha256(
            json.dumps(
                {"queries": query_list, "chunks": [c["chunk_id"] for c in ordered]},
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest(),
    }
