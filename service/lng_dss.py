"""FastAPI decision-support surface for the ten LNG forward contracts."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import store  # noqa: E402
from engine import knowledge, llm, telemetry  # noqa: E402
from engine.contracts import CONTRACTS, REFERENCE_AS_OF  # noqa: E402
from engine.reconcile_10_contracts import value_all  # noqa: E402
from pipeline.registry import INPUTS  # noqa: E402

DB_PATH = os.environ.get("LNG_PIT_DB", str(store.DEFAULT_DB_PATH))
WEB_DIR = BASE_DIR / "web" / "lng_dss"
DATA_DIR = BASE_DIR / "data"
REFRESH_TOOLTIP_METRICS = (
    "terminal_utilization",
    "LNG",
    "WAH",
    "JKM",
    "revision_vintage",
)
_REFRESH_LOCK = threading.Lock()
_REFRESH_JOBS: dict[str, dict[str, Any]] = {}
_REFRESH_ACTIVE: str | None = None


def _citation(
    metric_id: str,
    as_of_utc: str,
    alpha: float | None,
    regime: str,
    fact: str,
    vector_source_doc: str,
) -> dict[str, Any]:
    words = fact.split()
    if len(words) > 35:
        fact = " ".join(words[:35])
    return {
        "metric_id": metric_id,
        "as_of_utc": as_of_utc,
        "alpha_spread_mmbtu": alpha,
        "regime": regime,
        "vector_source_doc": vector_source_doc,
        "dss_fact": fact,
    }


def _citation_regime(metric_id: str, raw: Any) -> str:
    value = str(raw or "").upper()
    if value in {"SRMC", "LRMC", "BOTTLENECK"}:
        return value
    key = metric_id.lower()
    if any(token in key for token in ("freight", "canal", "chokepoint", "route", "berth")):
        return "BOTTLENECK"
    if any(token in key for token in ("feedgas", "upstream", "liquefaction", "fundamental")):
        return "LRMC"
    return "SRMC"


def _default_fact(value: dict[str, Any]) -> str:
    """One specific sentence for a visual point, so a citation never falls back to boilerplate."""
    if value.get("metric_name"):
        amount = value.get("value_numeric")
        if amount is None:
            amount = value.get("value_text")
        if isinstance(amount, (int, float)):
            amount = f"{amount:g}"
        unit = value.get("unit") or ""
        return (
            f"{value.get('source_id') or 'Free source'} reports {value['metric_name']} "
            f"{value.get('entity_key') or ''} = {amount} {unit} available {value.get('available_at') or 'at cutoff'}; "
            "this PIT vintage feeds the reconciliation."
        )
    if value.get("input_id") and value.get("input_name"):
        return (
            f"{value['input_id']} {value['input_name']} supplies {value.get('observations', 0)} observations "
            f"and {value.get('constraints', 0)} constraints at status {value.get('status') or 'PIT_MISSING'}."
        )
    if value.get("label") and value.get("metric"):
        if value.get("value") is None:
            return f"{value['label']} {value['metric']} is PIT_MISSING at cutoff, so this route cannot be costed."
        return (
            f"{value['label']} {value['metric']} = {value['value']} {value.get('unit') or ''} "
            f"observed {value.get('available_at') or 'at cutoff'}."
        )
    if value.get("cargo_mmbtu"):
        return (
            f"Cargo {value['cargo_mmbtu']} MMBtu loses {value.get('bog_lost_mmbtu', 0):.0f} MMBtu to boil-off; "
            f"freight ${value.get('total_freight_usd', 0):.0f} sets the DES netback."
        )
    if value.get("id") and value.get("kind") == "contract":
        return f"Contract {str(value['id']).split(':')[-1]} is a target curve node; observed inputs feed its bottom-up fundamental."
    if value.get("id") and value.get("kind"):
        return f"{value['kind']} {value['id']} is a PIT lineage node with status {value.get('status') or 'PIT_MISSING'}."
    return "Point-in-time value from the cited free source; missing upstream fields remain PIT_MISSING."


def _attach_citations(
    value: Any,
    as_of_utc: str,
    vector_source_doc: str,
    fallback_metric: str,
) -> None:
    if isinstance(value, list):
        for item in value:
            _attach_citations(item, as_of_utc, vector_source_doc, fallback_metric)
        return
    if not isinstance(value, dict):
        return
    if "citation_payload" not in value:
        metric = str(
            value.get("contract_root")
            or value.get("metric_id")
            or value.get("metric_name")
            or value.get("item_id")
            or value.get("obs_id")
            or value.get("constraint_id")
            or value.get("id")
            or value.get("stage")
            or value.get("label")
            or ("cargo" if value.get("cargo_mmbtu") else fallback_metric)
        )
        if value.get("contract_root") and value.get("contract_month"):
            metric = f"{value['contract_root']}-{value['contract_month']}"
        alpha = value.get("alpha_spread_mmbtu")
        if alpha is None:
            alpha = value.get("alpha")
        if not isinstance(alpha, (int, float)):
            alpha = None
        fact = str(
            value.get("dss_fact")
            or value.get("missing_reason")
            or value.get("detail")
            or value.get("hedge_detail")
            or _default_fact(value)
        )
        value["citation_payload"] = _citation(
            metric,
            str(value.get("as_of_utc") or as_of_utc),
            float(alpha) if alpha is not None else None,
            _citation_regime(metric, value.get("regime") or value.get("status")),
            fact,
            vector_source_doc,
        )
    for key, item in value.items():
        if key in {"citation_payload", "lineage", "citations", "hh", "inputs"}:
            continue
        _attach_citations(item, as_of_utc, vector_source_doc, fallback_metric)


def _conn() -> Any:
    conn = store.connect(DB_PATH)
    conn.row_factory = __import__("sqlite3").Row
    return conn


def _latest_run(conn: Any, as_of: str | None = None) -> dict[str, Any] | None:
    """Return the newest completed collector run that actually published valuations."""
    sql = (
        "SELECT r.run_id, r.as_of_utc FROM collector_runs r"
        " WHERE r.status = 'ok'"
        " AND EXISTS (SELECT 1 FROM contract_valuations v WHERE v.as_of_utc = r.as_of_utc)"
    )
    params: list[Any] = []
    if as_of is not None:
        sql += " AND r.as_of_utc <= ?"
        params.append(as_of)
    sql += " ORDER BY r.finished_at DESC, r.started_at DESC LIMIT 1"
    try:
        row = conn.execute(sql, params).fetchone()
    except sqlite3.OperationalError:
        return None
    return dict(row) if row else None


def _resolve_as_of(conn: Any, as_of: str | None) -> str:
    if as_of is not None:
        return as_of
    now = _utc_now()
    run = _latest_run(conn, now)
    if run is not None:
        return run["as_of_utc"]
    latest = conn.execute(
        "SELECT MAX(as_of_utc) AS as_of FROM contract_valuations WHERE as_of_utc <= ?",
        (now,),
    ).fetchone()
    return latest["as_of"] if latest and latest["as_of"] else REFERENCE_AS_OF


def _rows(conn: Any, as_of: str | None) -> list[dict[str, Any]]:
    as_of = _resolve_as_of(conn, as_of)
    rows = conn.execute(
        "SELECT * FROM contract_valuations WHERE as_of_utc = ? ORDER BY contract_root, contract_month",
        (as_of,),
    ).fetchall()
    parsed = []
    for row in rows:
        item = dict(row)
        item["lineage"] = json.loads(item.pop("lineage_json") or "{}")
        item["missing_inputs"] = json.loads(item.get("missing_inputs") or "[]")
        parsed.append(item)
    return parsed


def _inputs(conn: Any, as_of: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT i.input_id, i.input_name, i.target_contracts, i.source_name, i.source_url,"
        " COUNT(o.obs_id) AS observations, MAX(o.retrieved_at) AS last_observed,"
        " COUNT(DISTINCT a.artifact_id) AS artifacts"
        " FROM input_registry i"
        " LEFT JOIN source_observations o"
        " ON o.input_id = i.input_id AND o.available_at <= ?"
        " LEFT JOIN raw_artifacts a ON a.artifact_id = o.artifact_id"
        " GROUP BY i.input_id ORDER BY i.input_id",
        (as_of,),
    ).fetchall()
    constraints = {
        r["input_id"]: r["n"]
        for r in conn.execute(
            "SELECT input_id, COUNT(*) AS n FROM access_constraints GROUP BY input_id"
        ).fetchall()
    }
    out = []
    for row in rows:
        item = dict(row)
        item["constraints"] = constraints.get(item["input_id"], 0)
        item["status"] = "OBSERVED" if item["observations"] else "ACCESS_CONSTRAINT"
        out.append(item)
    return out


def _constraints(conn: Any, as_of: str | None = None) -> list[dict[str, Any]]:
    if as_of is None:
        rows = conn.execute(
            "SELECT constraint_id, input_id, source_url, attempted_at, error_code, detail"
            " FROM access_constraints ORDER BY attempted_at DESC LIMIT 40"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT constraint_id, input_id, source_url, attempted_at, error_code, detail"
            " FROM access_constraints WHERE attempted_at <= ? ORDER BY attempted_at DESC LIMIT 40",
            (as_of,),
        ).fetchall()
    return [dict(r) for r in rows]


def _revision_timeline(conn: Any, as_of: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT obs_id, input_id, metric_name, entity_key, delivery_period, value_numeric, unit,"
            " published_at, available_at, source_id, quality_flags FROM source_observations"
            " WHERE available_at <= ? ORDER BY available_at DESC LIMIT 30",
            (as_of,),
        ).fetchall()
    ]


def _chokepoints(conn: Any, as_of: str) -> list[dict[str, Any]]:
    wanted = [
        ("panama_canal_transit_days", "Panama Canal"),
        ("suez_canal_transit_days", "Suez Canal"),
        ("strait_of_hormuz_transit_days", "Strait of Hormuz"),
        ("malacca_strait_transit_days", "Malacca Strait"),
        ("port_charges_roundtrip_usd", "Sabine Pass"),
        ("regas_usd_mmbtu", "Rotterdam"),
    ]
    out = []
    for metric, label in wanted:
        row = conn.execute(
            "SELECT value_numeric, unit, available_at, source_url, entity_key FROM source_observations"
            " WHERE metric_name = ? AND available_at <= ? ORDER BY available_at DESC LIMIT 1",
            (metric, as_of),
        ).fetchone()
        out.append(
            {
                "label": label,
                "metric": metric,
                "value": row["value_numeric"] if row else None,
                "unit": row["unit"] if row else None,
                "available_at": row["available_at"] if row else None,
                "source_url": row["source_url"] if row else None,
                "status": "OBSERVED" if row else "PIT_MISSING",
            }
        )
    return out


def _observations(conn: Any, as_of: str, limit: int = 600) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT obs_id, input_id, metric_name, entity_key, delivery_period, value_numeric,"
            " value_text, unit, published_at, available_at, source_url, source_id, quality_flags"
            " FROM source_observations WHERE available_at <= ?"
            " ORDER BY available_at DESC, metric_name LIMIT ?",
            (as_of, limit),
        ).fetchall()
    ]


def _value_chain(rows: list[dict[str, Any]], cargo: dict[str, Any]) -> list[dict[str, Any]]:
    if not rows or not cargo:
        return []
    jkm = next(
        (r for r in rows if r["contract_root"] == "JKM" and r["contract_month"] == "2027-SUM"),
        None,
    )
    hh = rows[0]["lineage"].get("hh", {}).get("value")
    fob = cargo.get("fob_usgc_unit")
    freight = cargo.get("freight_unit")
    des = cargo.get("des_japan_unit")
    regas = cargo.get("regas_usd_mmbtu")
    destination = jkm.get("market_settle_price") if jkm else None
    if None in (hh, fob, freight, des, regas, destination):
        return []
    return [
        {"stage": "Upstream feedgas (HH market input)", "unit_usd_mmbtu": hh, "kind": "input"},
        {"stage": "Liquefaction tolling", "unit_usd_mmbtu": fob - hh, "kind": "cost"},
        {"stage": "Maritime freight and BOG", "unit_usd_mmbtu": freight, "kind": "cost"},
        {"stage": "Regasification", "unit_usd_mmbtu": regas, "kind": "cost"},
        {"stage": "Destination margin", "unit_usd_mmbtu": destination - des - regas, "kind": "margin"},
        {"stage": "JKM market value", "unit_usd_mmbtu": destination, "kind": "output"},
    ]


def _schematic(rows: list[dict[str, Any]], cargo: dict[str, Any]) -> list[dict[str, Any]]:
    if not rows or not cargo:
        return []
    jkm = next(
        (r for r in rows if r["contract_root"] == "JKM" and r["contract_month"] == "2027-SUM"),
        None,
    )
    hh = rows[0]["lineage"].get("hh", {}).get("value")
    fob = cargo.get("fob_usgc_unit")
    freight = cargo.get("freight_unit")
    delivered = cargo.get("delivered_mmbtu")
    regas = cargo.get("regas_usd_mmbtu")
    bog_pct = cargo.get("bog_loss_pct")
    destination = jkm.get("market_settle_price") if jkm else None
    if None in (hh, fob, freight, delivered, regas, bog_pct, destination) or delivered <= 0:
        return []
    port_charge_unit = 180000.0 / delivered
    transit_freight = freight - port_charge_unit
    cumulative = float(hh)
    stages = [
        {
            "label": "Upstream Basin Extraction",
            "tier": "top",
            "cost": float(hh),
            "loss_pct": 0.0,
            "netback": cumulative,
            "status": "positive",
        },
        {
            "label": "Interstate Feedgas Pipeline",
            "tier": "top",
            "cost": None,
            "loss_pct": None,
            "netback": cumulative,
            "status": "PIT_MISSING",
            "detail": "Interstate feedgas tariff is not in the free-source set; HH is a Henry Hub market input.",
        },
        {
            "label": "Liquefaction & Storage",
            "tier": "top",
            "cost": float(fob) - float(hh),
            "loss_pct": 0.0,
            "netback": cumulative + (float(fob) - float(hh)),
            "status": "positive",
        },
    ]
    cumulative = float(fob)
    stages.append(
        {
            "label": "Laden Tanker Transit",
            "tier": "top",
            "cost": transit_freight,
            "loss_pct": float(bog_pct) * 100.0,
            "netback": cumulative + transit_freight,
            "status": "positive",
        }
    )
    cumulative += transit_freight
    stages.extend(
        [
            {
                "label": "Berth Unloading",
                "tier": "bottom",
                "cost": port_charge_unit,
                "loss_pct": 0.0,
                "netback": cumulative + port_charge_unit,
                "status": "positive",
            },
            {
                "label": "Regasification Terminal",
                "tier": "bottom",
                "cost": float(regas),
                "loss_pct": 0.0,
                "netback": cumulative + port_charge_unit + float(regas),
                "status": "positive",
            },
            {
                "label": "Regional Distribution Grid",
                "tier": "bottom",
                "cost": None,
                "loss_pct": None,
                "netback": cumulative + port_charge_unit + float(regas),
                "status": "PIT_MISSING",
                "detail": "Regional distribution tariff is not in the free-source set.",
            },
            {
                "label": "Downstream Power/Industrial Burn",
                "tier": "bottom",
                "cost": None,
                "loss_pct": None,
                "netback": float(destination) - cumulative - port_charge_unit - float(regas),
                "status": "positive",
                "detail": "JKM market value less observed landed cost.",
            },
        ]
    )
    return stages


def _matrix(rows: list[dict[str, Any]]) -> dict[str, Any]:
    months = ["2027-01", "2027-03", "2027-05", "2027-07", "2027-09", "2028-01"]
    definitions = [
        {"key": "WAH", "label": "Permian / Waha"},
        {"key": None, "label": "Haynesville", "missing": "INP-05 ACCESS_CONSTRAINT"},
        {"key": "LNG", "label": "USGC FOB"},
        {"key": None, "label": "Qatar Ras Laffan", "missing": "No free Qatar netback feed"},
        {"key": "TFM", "label": "TTF"},
        {"key": "JKM", "label": "JKM"},
    ]
    by_key = {(r["contract_root"], r["contract_month"]): r for r in rows}
    month_to_contract = {"2027-07": "2027-SUM", "2028-01": "2028-WIN"}
    cells = []
    for definition in definitions:
        for month in months:
            contract_month = month_to_contract.get(month)
            row = by_key.get((definition["key"], contract_month)) if definition["key"] and contract_month else None
            if row is None:
                cells.append(
                    {
                        "root": definition["key"],
                        "label": definition["label"],
                        "month": month,
                        "market": None,
                        "fundamental": None,
                        "alpha": None,
                        "unit": None,
                        "regime": "PIT_MISSING",
                        "cost_regime": "INSUFFICIENT_PIT",
                        "missing": True,
                        "missing_reason": definition.get("missing", "PIT_MISSING"),
                    }
                )
            else:
                cells.append(
                    {
                        "root": row["contract_root"],
                        "label": definition["label"],
                        "month": month,
                        "market": row["market_settle_price"],
                        "fundamental": row["fundamental_price"],
                        "alpha": row["alpha_spread_mmbtu"],
                        "unit": row["unit"],
                        "regime": row["regime"],
                        "cost_regime": row["lineage"].get("cost_regime"),
                        "missing": bool(row["fundamental_price"] is None),
                    }
                )
    roots = ["NG", "MNG", "LNG", "GPF", "TFM", "TTE", "M", "JKM", "WAH", "B"]
    return {"months": months, "roots": roots, "rows": definitions, "cells": cells}


def _dag(
    conn: Any,
    rows: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    constraints: list[dict[str, Any]],
    as_of: str,
) -> dict[str, Any]:
    inputs = _inputs(conn, as_of)
    nodes = []
    for item in inputs:
        nodes.append(
            {
                "id": item["input_id"],
                "label": item["input_id"],
                "kind": "input",
                "status": item["status"],
                "observations": item["observations"],
                "constraints": item["constraints"],
            }
        )
    for root in sorted({r["contract_root"] for r in rows}):
        nodes.append({"id": f"contract:{root}", "label": root, "kind": "contract", "status": "OBSERVED"})
    edges = []
    for item in inputs:
        for root in str(item.get("target_contracts") or "").split(","):
            if root.strip():
                edges.append({"source": item["input_id"], "target": f"contract:{root.strip()}", "relation": "feeds"})
    revisions = _revisions(conn, as_of)
    for revision in revisions:
        nodes.append(
            {
                "id": "revision:" + revision["obs_id"],
                "label": revision["input_id"] + " revision",
                "kind": "revision",
                "status": "OBSERVED",
            }
        )
        edges.append(
            {
                "source": revision["input_id"],
                "target": "revision:" + revision["obs_id"],
                "relation": "revises",
            }
        )
    corrections = [t for t in timeline if "CORRECTION" in str(t.get("quality_flags") or "")]
    return {
        "nodes": nodes,
        "edges": edges,
        "timeline": timeline,
        "constraints": constraints,
        "revisions": revisions,
        "revision_count": len(corrections),
        "pit_rule": "available_at <= as_of_utc",
    }


def _revisions(conn: Any, as_of: str) -> list[dict[str, Any]]:
    current_rows = conn.execute(
        "SELECT obs_id, input_id, metric_name, entity_key, delivery_period, value_numeric, unit,"
        " available_at, quality_flags, lineage_json FROM source_observations"
        " WHERE quality_flags LIKE '%CORRECTION%' AND available_at <= ?"
        " ORDER BY available_at DESC",
        (as_of,),
    ).fetchall()
    revisions: list[dict[str, Any]] = []
    for current in current_rows:
        prior = conn.execute(
            "SELECT obs_id, value_numeric, unit, available_at, lineage_json FROM source_observations"
            " WHERE input_id = ? AND metric_name = ? AND entity_key = ?"
            " AND COALESCE(delivery_period, '') = COALESCE(?, '')"
            " AND available_at < ? AND value_numeric IS NOT NULL"
            " ORDER BY available_at DESC LIMIT 1",
            (
                current["input_id"],
                current["metric_name"],
                current["entity_key"],
                current["delivery_period"],
                current["available_at"],
            ),
        ).fetchone()
        if prior is None or current["value_numeric"] is None:
            continue
        current_lineage = json.loads(current["lineage_json"] or "{}")
        prior_lineage = json.loads(prior["lineage_json"] or "{}")
        current_formula = current_lineage.get("formula")
        prior_formula = prior_lineage.get("formula")
        formula_changed = bool(prior_formula and current_formula and prior_formula != current_formula)
        revisions.append(
            {
                "obs_id": current["obs_id"],
                "input_id": current["input_id"],
                "metric_name": current["metric_name"],
                "entity_key": current["entity_key"],
                "delivery_period": current["delivery_period"],
                "unit": current["unit"],
                "current_value": current["value_numeric"],
                "prior_value": prior["value_numeric"],
                "prior_unit": prior["unit"],
                "prior_obs_id": prior["obs_id"],
                "available_at": current["available_at"],
                "prior_available_at": prior["available_at"],
                "unit_changed": prior["unit"] != current["unit"],
                "prior_formula": prior_formula,
                "current_formula": current_formula,
                "formula_changed": formula_changed,
                "revision_kind": "FORMULA_CORRECTION" if formula_changed else "VALUE_CORRECTION",
                "delta": (
                    current["value_numeric"] - prior["value_numeric"]
                    if prior["unit"] == current["unit"]
                    else None
                ),
                "quality_flags": current["quality_flags"],
            }
        )
    return revisions


def _risk(rows: list[dict[str, Any]], baro: dict[str, Any]) -> dict[str, Any]:
    values = sorted(float(r["alpha_spread_mmbtu"]) for r in rows if r.get("alpha_spread_mmbtu") is not None)
    n = len(values)
    if not n:
        return {"status": "PIT_MISSING", "values": [], "sessions": 0}
    threshold = values[-2] if n >= 2 else values[-1]
    tail = [v for v in values if v > threshold]
    losses = [v for v in values if v < 0]
    var_index = max(0, int(math.ceil(0.05 * n)) - 1)
    es_slice = values[: max(1, var_index + 1)]
    return {
        "status": "OBSERVED",
        "values": values,
        "sessions": n,
        "positive": sum(1 for v in values if v > 0),
        "negative": len(losses),
        "zero": sum(1 for v in values if v == 0),
        "p_up": round(sum(1 for v in values if v > 0) / n, 4),
        "p_down": round(len(losses) / n, 4),
        "tail_threshold": threshold,
        "tail_mass": round(len(tail) / n, 4),
        "var_95_usd_mmbtu": round(values[var_index], 6),
        "expected_shortfall_usd_mmbtu": round(sum(es_slice) / len(es_slice), 6),
        "hedge_effectiveness": "PIT_MISSING",
        "hedge_detail": "No paired hedge P&L history is ingested; hedge ratio is not assumed.",
        "barometer": baro,
    }


def _module_payload(conn: Any, rows: list[dict[str, Any]], as_of: str) -> list[dict[str, Any]]:
    cargo = rows[0]["lineage"].get("cargo", {}) if rows else {}
    chokepoints = _chokepoints(conn, as_of)
    timeline = _revision_timeline(conn, as_of)
    constraints = _constraints(conn, as_of)
    graph = knowledge.graph(conn)
    baro = _bootstrap_barometer(conn)
    observations = _observations(conn, as_of)
    value_chain = _value_chain(rows, cargo)
    matrix = _matrix(rows)
    dag = _dag(conn, rows, timeline, constraints, as_of)
    risk = _risk(rows, baro)
    modules = [
        {
            "module_id": 1,
            "name": "End-to-End LNG Value-Chain & Margin Leakage Flow",
            "chart": "value_chain_flow",
            "status": "OBSERVED" if value_chain else "PIT_MISSING",
            "series": {"stages": value_chain, "schematic": _schematic(rows, cargo), "cargo": cargo},
        },
        {
            "module_id": 2,
            "name": "Interactive Maritime Route & Floating Storage Triangle Map",
            "chart": "maritime_map",
            "status": (
                "OBSERVED"
                if any(item["status"] == "OBSERVED" for item in chokepoints)
                else "PIT_MISSING"
            ),
            "series": {"chokepoints": chokepoints, "contracts": rows, "cargo": cargo},
        },
        {
            "module_id": 3,
            "name": "Multi-Terminal Cargo Loading, Outage & Diversion Swimlane Timeline",
            "chart": "cargo_swimlane",
            "status": "PIT_MISSING",
            "status_detail": "No free AIS or terminal nomination feed is available; observation timestamps are shown as a PIT event lane.",
            "series": {
                "events": observations,
                "ais": "PIT_MISSING",
                "lanes": [
                    {"id": "us_feedgas", "label": "US LNG feedgas (aggregate)", "kind": "terminal", "status": "PIT_MISSING", "metric": "lng_feedgas_bcfd", "detail": "No free aggregate LNG feedgas series is present in the PIT store"},
                    {"id": "sabine_t6", "label": "Sabine Pass T6", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free train nomination feed"},
                    {"id": "corpus_t3", "label": "Corpus Christi T3", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free train nomination feed"},
                    {"id": "cameron_t1", "label": "Cameron T1", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free train nomination feed"},
                    {"id": "freeport_t1", "label": "Freeport T1", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free train nomination feed"},
                    {"id": "ras_laffan_qg2", "label": "Ras Laffan QG2", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free Qatar nomination feed"},
                    {"id": "gorgon_t1", "label": "Gorgon T1", "kind": "terminal", "status": "PIT_MISSING", "detail": "No free Australia nomination feed"},
                    {"id": "ais_carriers", "label": "LNG carriers (AIS)", "kind": "carrier", "status": "PIT_MISSING", "detail": "No free AIS feed"},
                ],
            },
        },
        {
            "module_id": 4,
            "name": "Basin Supply-Stack & Arbitrage Warning Matrix",
            "chart": "supply_stack_matrix",
            "status": "OBSERVED" if matrix["cells"] else "PIT_MISSING",
            "series": matrix,
        },
        {
            "module_id": 5,
            "name": "High-Density Telemetry & Feedgas Micro-Bar Heatmap",
            "chart": "telemetry_microbar",
            "status": "OBSERVED" if baro["items_total"] else "PIT_MISSING",
            "series": {"barometer": baro, "observations": observations, "events_loaded": len(observations)},
        },
        {
            "module_id": 6,
            "name": "Point-in-Time (PIT) Cargo Flow & Revision Lineage DAG",
            "chart": "pit_dag",
            "status": "OBSERVED" if timeline else "PIT_MISSING",
            "series": dag,
        },
        {
            "module_id": 7,
            "name": "Interactive Anomaly Callout & JSON Provenance Inspector",
            "chart": "anomaly_inspector",
            "status": "OBSERVED" if observations else "PIT_MISSING",
            "series": {"observations": observations, "rows": rows, "constraints": constraints},
        },
        {
            "module_id": 8,
            "name": "Quantitative Alpha Risk & Tail-Probability Multi-Panel Grid",
            "chart": "alpha_risk_grid",
            "status": risk["status"],
            "series": {"risk": risk, "rows": rows, "telemetry": baro, "graph": graph},
        },
    ]
    return modules


def _bootstrap_barometer(conn: Any) -> dict[str, Any]:
    rows = telemetry.latest(conn)
    if not rows:
        trace_id = "trc_bootstrap"
        telemetry.emit_trace(
            conn,
            trace_id,
            {
                "T01": {"value_text": "bootstrap", "detail": {"event": "api_startup"}},
                "T36": {"value_text": REFERENCE_AS_OF, "unit": "iso8601"},
                "T37": {"value_text": trace_id, "detail": {"append_only": True}},
            },
        )
        return telemetry.barometer(conn, trace_id)
    return telemetry.barometer(conn, rows[0]["trace_id"])


def build_payload(as_of: str | None = None) -> dict[str, Any]:
    conn = _conn()
    try:
        store.migrate(conn)
        store.seed_input_registry(conn)
        store.seed_reference_anchors(conn)
        if not conn.execute("SELECT COUNT(*) AS n FROM contract_valuations").fetchone()["n"]:
            value_all(conn, as_of or REFERENCE_AS_OF)
        effective_as_of = as_of
        rows = _rows(conn, effective_as_of)
        if not rows:
            raise HTTPException(status_code=503, detail="no PIT valuations available")
        actual_as_of = rows[0]["as_of_utc"]
        knowledge.seed_knowledge(conn)
        evidence = knowledge.evidence_context_many(
            conn,
            (
                "LNG arbitrage freight Panama boil-off Henry Hub JKM TTF basis point-in-time",
                "terminal feedgas utilization nomination ambient temperature AIS draft",
                "SRMC LRMC marginal cost merit order breakeven FOB DES",
                "upstream basin production rig count Waha associated gas ethane rejection",
                "PIT revision vintage anomaly EIA monthly export storage",
            ),
            top_k=6,
            per_query=3,
            workers=4,
        )
        cargo = rows[0]["lineage"].get("cargo", {})
        baro = _bootstrap_barometer(conn)
        telemetry_rows = telemetry.latest(conn)
        modules = _module_payload(conn, rows, actual_as_of)
        risk = _risk(rows, baro)
        run = _latest_run(conn, actual_as_of)
        payload = {
            "schema_version": "lng-dss-1.0.0",
            "as_of_utc": actual_as_of,
            "run_id": run["run_id"] if run else None,
            "vector_source_doc": (
                evidence["citations"][0]["vector_source_doc"]
                if evidence.get("citations")
                else "PROJECT_REQUIREMENTS.md#1"
            ),
            "generated_at_utc": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "solver_version": rows[0]["solver_version"],
            "contracts": rows,
            "cargo": cargo,
            "inputs": _inputs(conn, actual_as_of),
            "constraints": _constraints(conn, actual_as_of),
            "chokepoints": _chokepoints(conn, actual_as_of),
            "evidence": evidence,
            "citations": evidence["citations"],
            "telemetry": {
                "items_total": len(telemetry_rows),
                "measured": sum(1 for r in telemetry_rows if r["status"] == "MEASURED"),
                "unavailable": sum(1 for r in telemetry_rows if r["status"] == "UNAVAILABLE"),
                "items": [
                    {
                        **dict(r),
                        "variable_id": r["item_id"],
                        "variable_name": r["item_name"],
                    }
                    for r in telemetry_rows
                ],
                "barometer": baro,
            },
            "cost_governor": llm.budget_state(conn),
            "observations": _observations(conn, actual_as_of),
            "knowledge_graph": knowledge.graph(conn),
            "archetypes": llm.archetype_manifest(),
            "value_chain": _value_chain(rows, cargo),
            "matrix": _matrix(rows),
            "risk": risk,
            "modules": modules,
            "pit_badges": {
                "missing_inputs": sum(len(r["missing_inputs"]) for r in rows),
                "access_constraints": len(_constraints(conn, actual_as_of)),
                "observed_inputs": sum(
                    1 for i in _inputs(conn, actual_as_of) if i["status"] == "OBSERVED"
                ),
                "total_inputs": len(INPUTS),
            },
        }
        for row in rows:
            lineage = row.get("lineage") or {}
            reason = lineage.get("fundamental_missing") or "observed PIT inputs"
            row["dss_fact"] = (
                f"{row['contract_root']} {row['contract_month']} alpha is market minus bottom-up "
                f"fundamental; {reason}."
            )
        for cell in payload["matrix"]["cells"]:
            cell["dss_fact"] = (
                f"{cell['label']} {cell['month']} alpha is market minus bottom-up fundamental; "
                f"{cell.get('missing_reason') or 'PIT inputs observed'}."
            )
        source_doc = (
            evidence["citations"][0]["vector_source_doc"]
            if evidence.get("citations")
            else "PROJECT_REQUIREMENTS.md#1"
        )
        for branch in (
            payload["contracts"],
            payload["cargo"],
            payload["inputs"],
            payload["constraints"],
            payload["chokepoints"],
            payload["observations"],
            payload["telemetry"]["items"],
            payload["knowledge_graph"],
            payload["value_chain"],
            payload["matrix"],
            payload["risk"],
            payload["modules"],
        ):
            _attach_citations(branch, actual_as_of, source_doc, "lng-dss")
        return payload
    finally:
        conn.close()


_TOOLTIP_TOKENS = {
    "A": ("feedgas", "utilization", "terminal", "berth", "draft", "loading"),
    "B": ("srmc", "lrmc", "breakeven", "fob", "des", "freight", "netback"),
    "C": ("production", "rig_count", "basin", "waha", "associated", "ethane"),
    "D": ("charter", "voyage", "floating", "storage", "bog", "contango", "vessel"),
    "E": ("revision", "vintage", "stale", "pit", "trace", "constraint"),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tooltip_observations(conn: Any, metric_id: str, as_of_utc: str) -> list[dict[str, Any]]:
    archetype = llm.archetype_for(metric_id)
    tokens = _TOOLTIP_TOKENS.get(archetype, ())
    clauses: list[str] = []
    params: list[Any] = [as_of_utc]
    for token in tokens:
        clauses.append("(lower(metric_name) LIKE ? OR lower(entity_key) LIKE ?)")
        params.extend((f"%{token}%", f"%{token}%"))
    rows = conn.execute(
        "SELECT obs_id, metric_name, entity_key, delivery_period, value_numeric, value_text, unit,"
        " available_at, source_id FROM source_observations WHERE available_at <= ? AND ("
        + " OR ".join(clauses)
        + ") ORDER BY available_at DESC, obs_id DESC LIMIT 80",
        params,
    ).fetchall()
    deduped: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for row in rows:
        key = row["metric_name"]
        if key in seen:
            continue
        seen.add(key)
        deduped.append(dict(row))
        if len(deduped) == 12:
            break
    return deduped


def _context_for(payload: dict[str, Any], metric_id: str, conn: Any = None) -> dict[str, Any]:
    rows = payload["contracts"]
    row = next((r for r in rows if r["contract_root"] == metric_id), None)
    if row is None:
        row = next((r for r in rows if metric_id in r["lineage"].get("cargo", {})), rows[0])
    owns_conn = conn is None
    if conn is None:
        conn = _conn()
    try:
        physical = _tooltip_observations(conn, metric_id, payload["as_of_utc"])
    finally:
        if owns_conn:
            conn.close()
    cargo = payload["cargo"]
    badges = payload.get("pit_badges") or {}
    barometer = (payload.get("telemetry") or {}).get("barometer") or {}
    physical_excerpt = "; ".join(
        f"{obs['metric_name']}={obs['value_numeric']} {obs['unit']}"
        for obs in physical
        if obs.get("value_numeric") is not None
    )
    identity_excerpt = (
        f"contract root={row['contract_root']} month={row['contract_month']} "
        f"fundamental={row['fundamental_price']} market={row['market_settle_price']} "
        f"basis={row['basis_spread']} alpha={row['alpha_spread_mmbtu']} unit={row['unit']}; "
        f"cargo fob_usgc_unit={cargo['fob_usgc_unit']} freight_unit={cargo['freight_unit']} "
        f"des_japan_unit={cargo['des_japan_unit']} regas_usd_mmbtu={cargo['regas_usd_mmbtu']} "
        f"bog_lost_mmbtu={cargo['bog_lost_mmbtu']} delivered_mmbtu={cargo['delivered_mmbtu']} "
        f"cargo_mmbtu={cargo['cargo_mmbtu']} feedgas_mmbtu={cargo['feedgas_mmbtu']} "
        f"total_freight_usd={cargo['total_freight_usd']} charter_cost_total={cargo['charter_cost_total']} "
        f"bunker_cost_total={cargo['bunker_cost_total']} voyage_days_laden={cargo['voyage_days_laden']} "
        f"bog_rate_per_day={cargo['bog_rate_per_day']}; "
        f"telemetry_unavailable={barometer.get('unavailable')} telemetry_measured={barometer.get('measured')} "
        f"missing_inputs={badges.get('missing_inputs')} access_constraints={badges.get('access_constraints')}; "
        f"physical {physical_excerpt}"
    )
    citations: list[dict[str, Any]] = [
        {
            "chunk_id": f"identity:{metric_id}:{payload['as_of_utc']}",
            "section": "Deterministic solver identity",
            "title": "PIT contract and cargo identity",
            "excerpt": identity_excerpt,
            "score": 1.0,
            "vector_source_doc": "engine/reconcile_10_contracts.py",
        }
    ]
    for obs in physical:
        if obs.get("value_numeric") is None:
            continue
        citations.append(
            {
                "chunk_id": f"obs:{obs['obs_id']}",
                "section": "PIT observation",
                "title": str(obs["metric_name"]),
                "excerpt": (
                    f"{obs['metric_name']}={obs['value_numeric']} {obs['unit']} "
                    f"entity={obs['entity_key']} available_at={obs['available_at']} "
                    f"source={obs['source_id']}"
                ),
                "score": 1.0,
                "vector_source_doc": str(obs["source_id"]),
            }
        )
        if len(citations) >= 4:
            break
    seen_chunks = {item["chunk_id"] for item in citations}
    for item in payload.get("citations", []):
        if item.get("chunk_id") not in seen_chunks:
            citations.append(item)
            seen_chunks.add(item.get("chunk_id"))
        if len(citations) >= 6:
            break
    context = {
        "metric_id": metric_id,
        "as_of_utc": payload["as_of_utc"],
        "contract": {
            "root": row["contract_root"],
            "month": row["contract_month"],
            "fundamental": row["fundamental_price"],
            "market": row["market_settle_price"],
            "basis": row["basis_spread"],
            "alpha_usd_mmbtu": row["alpha_spread_mmbtu"],
            "unit": row["unit"],
            "regime": row["regime"],
            "missing_inputs": row["missing_inputs"],
        },
        "physical": physical,
        "historical_regimes": [
            {
                "root": item["contract_root"],
                "month": item["contract_month"],
                "regime": item["regime"],
                "alpha_usd_mmbtu": item["alpha_spread_mmbtu"],
            }
            for item in rows[:6]
        ],
        "pit": {
            "badges": payload.get("pit_badges", {}),
            "constraints": payload.get("constraints", [])[:6],
            "telemetry": payload.get("telemetry", {}).get("barometer"),
        },
        "cargo": cargo,
        "citations": citations,
        "source_doc": row["lineage"].get("market", {}).get("source_id") or "PIT_OBSERVATIONS",
        "pit_badge": f"PIT: {payload['as_of_utc']} | SRC: "
        + str(row["lineage"].get("market", {}).get("source_id") or "PIT_OBSERVATIONS"),
    }
    return context


class RefreshRequest(BaseModel):
    as_of: str | None = None
    workers: int = 4
    warm_tooltips: bool = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = _conn()
    try:
        store.migrate(conn)
        store.seed_input_registry(conn)
        store.seed_reference_anchors(conn)
        knowledge.seed_knowledge(conn)
    finally:
        conn.close()
    yield


app = FastAPI(title="LNG Supply-Side Alpha DSS", version="1.0.0", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    conn = _conn()
    try:
        store.migrate(conn)
        count = conn.execute("SELECT COUNT(*) AS n FROM contract_valuations").fetchone()["n"]
        return {
            "status": "ok",
            "valuations": count,
            "knowledge_chunks": conn.execute("SELECT COUNT(*) AS n FROM knowledge_chunks").fetchone()["n"],
            "cost_governor": llm.budget_state(conn),
        }
    finally:
        conn.close()


@app.get("/api/v1/alpha-visuals/latest")
def alpha_visuals_latest(as_of: str | None = Query(default=None)) -> dict[str, Any]:
    return build_payload(as_of)


def _set_refresh_state(job_id: str, **fields: Any) -> None:
    with _REFRESH_LOCK:
        state = _REFRESH_JOBS.get(job_id)
        if state is not None:
            state.update(fields)


def _run_refresh(job_id: str, as_of: str, workers: int, warm_tooltips: bool) -> None:
    global _REFRESH_ACTIVE
    try:
        _set_refresh_state(job_id, status="running", step="ingest", started_at=_utc_now())
        from pipeline.free_fundamental_ingestor import run_ingestion

        summary = run_ingestion(DB_PATH, as_of, workers, None)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "ingestion_report.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )
        _set_refresh_state(
            job_id,
            step="reconcile",
            ingestion={
                "run_id": summary["run_id"],
                "inputs_observed": summary["inputs_observed"],
                "missing_inputs": summary["missing_inputs"],
                "observations": summary["observations"],
                "artifacts": summary["artifacts"],
                "constraints": summary["constraints"],
            },
        )
        conn = _conn()
        try:
            store.migrate(conn)
            store.seed_input_registry(conn)
            store.seed_reference_anchors(conn)
            rows = value_all(conn, as_of)
            (DATA_DIR / "valuation_report.json").write_text(
                json.dumps(rows, indent=2, sort_keys=True), encoding="utf-8"
            )
            _set_refresh_state(job_id, step="cache", valuations=len(rows))
            warmed: list[dict[str, Any]] = []
            payload = build_payload(as_of)
            if warm_tooltips:
                bucket = as_of[:13] + ":00:00Z"
                placeholders = ",".join("?" for _ in REFRESH_TOOLTIP_METRICS)
                with conn:
                    conn.execute(
                        "DELETE FROM semantic_cache WHERE cache_kind = 'tooltip'"
                        " AND timestamp_bucket = ? AND metric_id IN (" + placeholders + ")",
                        (bucket, *REFRESH_TOOLTIP_METRICS),
                    )
                for metric in REFRESH_TOOLTIP_METRICS:
                    warmed.append(
                        llm.generate_tooltip(
                            conn, metric, _context_for(payload, metric, conn), as_of
                        )
                    )
            _set_refresh_state(
                job_id,
                step="publish",
                warmed_tooltips=[
                    {
                        "metric_id": item["metric_id"],
                        "archetype": item["archetype"],
                        "generated_by": item["generated_by"],
                        "cache_hit": item["cache_hit"],
                    }
                    for item in warmed
                ],
            )
            manifest = {
                "published_at_utc": _utc_now(),
                "as_of_utc": payload["as_of_utc"],
                "api_endpoint": "/api/v1/alpha-visuals/latest",
                "modules": len(payload["modules"]),
                "archetypes": len(payload["archetypes"]),
                "telemetry_items": payload["telemetry"]["items_total"],
                "valuations": len(rows),
                "tooltip_cache": [
                    {
                        "metric_id": item["metric_id"],
                        "archetype": item["archetype"],
                        "timestamp_bucket": item["timestamp_bucket"],
                    }
                    for item in warmed
                ],
                "cost_governor": llm.budget_state(conn),
            }
            (DATA_DIR / "publish_manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
            )
            _set_refresh_state(
                job_id,
                status="complete",
                step="complete",
                finished_at=_utc_now(),
                publish_manifest=manifest,
            )
        finally:
            conn.close()
    except Exception as exc:
        _set_refresh_state(
            job_id,
            status="failed",
            step="failed",
            finished_at=_utc_now(),
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        with _REFRESH_LOCK:
            if _REFRESH_ACTIVE == job_id:
                _REFRESH_ACTIVE = None


@app.post("/api/v1/refresh", status_code=202)
def refresh(request: RefreshRequest) -> dict[str, Any]:
    global _REFRESH_ACTIVE
    as_of = request.as_of or _utc_now()
    with _REFRESH_LOCK:
        if _REFRESH_ACTIVE is not None:
            active = _REFRESH_JOBS.get(_REFRESH_ACTIVE, {})
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "REFRESH_IN_PROGRESS",
                    "job_id": _REFRESH_ACTIVE,
                    "step": active.get("step"),
                },
            )
        job_id = "refresh_" + uuid.uuid4().hex
        _REFRESH_JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "step": "queued",
            "as_of_utc": as_of,
            "created_at": _utc_now(),
            "warm_tooltips": request.warm_tooltips,
        }
        _REFRESH_ACTIVE = job_id
    thread = threading.Thread(
        target=_run_refresh,
        args=(job_id, as_of, max(1, min(request.workers, 8)), request.warm_tooltips),
        name=job_id,
        daemon=True,
    )
    thread.start()
    return {
        "status": "started",
        "job_id": job_id,
        "as_of_utc": as_of,
        "poll": f"/api/v1/refresh/{job_id}",
    }


@app.get("/api/v1/refresh/{job_id}")
def refresh_status(job_id: str) -> dict[str, Any]:
    with _REFRESH_LOCK:
        state = _REFRESH_JOBS.get(job_id)
        if state is None:
            raise HTTPException(status_code=404, detail="refresh job not found")
        return dict(state)


@app.get("/api/v1/tooltip/{metric_id}")
def tooltip(metric_id: str, as_of: str | None = Query(default=None)) -> dict[str, Any]:
    conn = _conn()
    try:
        resolved = _resolve_as_of(conn, as_of)
        cached = llm.cached_tooltip(conn, metric_id, resolved)
        if cached is not None:
            return cached
    finally:
        conn.close()
    payload = build_payload(resolved)
    conn = _conn()
    try:
        return llm.generate_tooltip(
            conn, metric_id, _context_for(payload, metric_id, conn), payload["as_of_utc"]
        )
    finally:
        conn.close()


@app.get("/api/v1/knowledge/domain")
def knowledge_domain(
    q: str = Query(default="cryogenic containment integrity IOW enterprise risk VaR weather"),
    top_k: int = Query(default=6, ge=1, le=20),
) -> dict[str, Any]:
    conn = _conn()
    try:
        store.migrate(conn)
        counts = knowledge.seed_knowledge(conn)
        hits = knowledge.retrieve(conn, q, top_k=top_k)
        return {
            "query": q,
            "hits": hits,
            "documents": counts["docs"],
            "chunks": counts["chunks"],
            "embedding_model": knowledge.EMBEDDING_MODEL,
            "source_doc": "knowledge/domain_knowledge.md",
        }
    finally:
        conn.close()


@app.get("/api/v1/telemetry/latest")
def telemetry_latest() -> dict[str, Any]:
    conn = _conn()
    try:
        rows = telemetry.latest(conn)
        if not rows:
            trace_id = "trc_bootstrap"
            telemetry.emit_trace(conn, trace_id, {"T01": {"value_text": "bootstrap"}})
            rows = telemetry.latest(conn, trace_id)
        return {
            "items": rows,
            "items_total": len(rows),
            "barometer": telemetry.barometer(conn, rows[0]["trace_id"]),
        }
    finally:
        conn.close()


@app.get("/api/v1/provenance/{obs_id}")
def provenance(obs_id: str) -> dict[str, Any]:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT o.*, a.sha256, a.local_path, a.byte_size, a.source_url AS artifact_url"
            " FROM source_observations o LEFT JOIN raw_artifacts a ON a.artifact_id = o.artifact_id"
            " WHERE o.obs_id = ?",
            (obs_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="observation not found")
        record = dict(row)
        observation = {
            key: record.get(key)
            for key in (
                "obs_id",
                "input_id",
                "metric_name",
                "entity_key",
                "delivery_period",
                "value_numeric",
                "value_text",
                "unit",
                "published_at",
                "available_at",
                "retrieved_at",
                "source_url",
                "source_id",
                "quality_flags",
                "artifact_id",
            )
        }
        artifact = {
            "sha256": record.get("sha256"),
            "local_path": record.get("local_path"),
            "byte_size": record.get("byte_size"),
            "source_url": record.get("artifact_url"),
        }
        return {
            "observation": observation,
            "artifact": artifact,
            "as_of_utc": record.get("available_at"),
            "vector_source_doc": record.get("source_id"),
            "dss_fact": {
                "metric_name": record.get("metric_name"),
                "value_numeric": record.get("value_numeric"),
                "value_text": record.get("value_text"),
                "unit": record.get("unit"),
                "entity_key": record.get("entity_key"),
                "delivery_period": record.get("delivery_period"),
                "quality_flags": record.get("quality_flags"),
            },
        }
    finally:
        conn.close()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


app.mount("/vendor", StaticFiles(directory=BASE_DIR / "web" / "vendor"), name="vendor")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
