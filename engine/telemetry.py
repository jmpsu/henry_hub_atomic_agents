"""The 49 observable inference variables required by Section 8."""

from __future__ import annotations

from typing import Any

from db import store

RAW = "raw_runtime_measurement"
DERIVED = "derived_indicator"
UNAVAILABLE = "UNAVAILABLE"
MEASURED = "MEASURED"

ITEMS: tuple[tuple[str, str, str], ...] = (
    ("T01", "Live Autoregressive Inference Execution Path", "execution"),
    ("T02", "Complete Per-Step Output-Logit Vectors", "execution"),
    ("T03", "Raw Logits and Probability Distributions", "execution"),
    ("T04", "Top-k and Top-p Candidate Sets", "execution"),
    ("T05", "Token Ranks and Log-Probabilities", "execution"),
    ("T06", "Sampling Temperature", "execution"),
    ("T07", "Predictive Entropy", "execution"),
    ("T08", "Perplexity", "execution"),
    ("T09", "Maximum-Probability Confidence", "execution"),
    ("T10", "Top-1 Top-2 Probability Margins", "execution"),
    ("T11", "Probability Mass Concentration", "execution"),
    ("T12", "Candidate-Ranking Permutations", "execution"),
    ("T13", "Per-Token Embedding Vectors", "internal"),
    ("T14", "Positional Encoding and RoPE State", "internal"),
    ("T15", "Per-Layer Residual-Stream Activations", "internal"),
    ("T16", "Pre- and Post-Normalization Hidden States", "internal"),
    ("T17", "Attention Query Projections", "internal"),
    ("T18", "Attention Key Projections", "internal"),
    ("T19", "Attention Value Projections", "internal"),
    ("T20", "Per-Head Attention Score Matrices", "internal"),
    ("T21", "Normalized Attention Weights", "internal"),
    ("T22", "Attention Output Projections", "internal"),
    ("T23", "MLP Intermediate Activations", "internal"),
    ("T24", "Gated Activation Values", "internal"),
    ("T25", "Residual Contributions", "internal"),
    ("T26", "Final-Layer Hidden Representations", "internal"),
    ("T27", "Evolving Key-Value Cache Tensors", "internal"),
    ("T28", "Computational Graph Execution Metadata", "hardware"),
    ("T29", "Device Placement", "hardware"),
    ("T30", "Numerical Precision and Quantization", "hardware"),
    ("T31", "Batch and Sequence Dimensions", "hardware"),
    ("T32", "Context-Window Occupancy", "hardware"),
    ("T33", "Token IDs and Tokenizer Mappings", "hardware"),
    ("T34", "Prompt-to-Generation Boundaries", "hardware"),
    ("T35", "Stop Conditions", "hardware"),
    ("T36", "Inference Timestamps", "hardware"),
    ("T37", "Append-Only Telemetry Preservation and Sync", "hardware"),
    ("T38", "Hidden-State Trajectories", "derived"),
    ("T39", "Representation Drift", "derived"),
    ("T40", "Attention Redistribution", "derived"),
    ("T41", "Logit-Space Directional Changes", "derived"),
    ("T42", "Competing Candidate Trajectories", "derived"),
    ("T43", "Uncertainty Dynamics", "derived"),
    ("T44", "Prediction-Distribution Divergence", "derived"),
    ("T45", "Predictive Entropy and Confidence-Margin Indicators", "derived"),
    ("T46", "Hidden-Representation and Attention-Pattern Variation Indicators", "derived"),
    ("T47", "Context-Evidence Alignment and Factual-Grounding Consistency", "derived"),
    ("T48", "Controlled Prompt-Perturbation Sensitivity", "derived"),
    ("T49", "Provenance Separation and Observable Directional Hallucination Barometer", "derived"),
)

_BY_ID = {item_id: (name, category) for item_id, name, category in ITEMS}


def emit_trace(conn: Any, trace_id: str, metrics: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    emitted: list[dict[str, Any]] = []
    for item_id, name, category in ITEMS:
        metric = metrics.get(item_id)
        status = metric.get("status", MEASURED) if metric else UNAVAILABLE
        detail = {"provenance": DERIVED if category == "derived" else RAW}
        if metric:
            detail.update(metric.get("detail", {}))
        if status == UNAVAILABLE:
            detail.setdefault("constraint", "RUNTIME_API_CONSTRAINT")
            detail.setdefault("reason", "hosted Workers AI does not expose this tensor or logit field")
        store.record_telemetry(
            conn,
            trace_id=trace_id,
            item_id=item_id,
            item_name=name,
            category=category,
            status=status,
            value_numeric=(metric or {}).get("value_numeric"),
            value_text=(metric or {}).get("value_text"),
            unit=(metric or {}).get("unit"),
            detail=detail,
        )
        emitted.append(
            {
                "item_id": item_id,
                "item_name": name,
                "category": category,
                "status": status,
                "value_numeric": (metric or {}).get("value_numeric"),
                "value_text": (metric or {}).get("value_text"),
                "unit": (metric or {}).get("unit"),
                "detail": detail,
            }
        )
    return emitted


def latest(conn: Any, trace_id: str | None = None) -> list[dict[str, Any]]:
    if trace_id is None:
        row = conn.execute(
            "SELECT trace_id FROM telemetry_events ORDER BY captured_at DESC LIMIT 1"
        ).fetchone()
        trace_id = row["trace_id"] if row else None
    if trace_id is None:
        return []
    rows = conn.execute(
        "SELECT * FROM telemetry_events WHERE trace_id = ? ORDER BY item_id", (trace_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def barometer(conn: Any, trace_id: str) -> dict[str, Any]:
    rows = latest(conn, trace_id)
    raw = [r for r in rows if r["category"] != "derived"]
    derived = [r for r in rows if r["category"] == "derived"]
    by_id = {r["item_id"]: r for r in rows}

    def value(item_id: str) -> float | None:
        row = by_id.get(item_id)
        return None if row is None else row["value_numeric"]

    grounding = value("T47")
    if grounding is None:
        directional = {
            "uncertainty_trend": "UNAVAILABLE",
            "prediction_instability": "UNAVAILABLE",
            "unsupported_inference": "UNAVAILABLE",
            "representation_drift": "RUNTIME_API_CONSTRAINT",
            "evidence_divergence": "UNAVAILABLE",
        }
    else:
        aligned = grounding >= 0.8
        directional = {
            "uncertainty_trend": "UNAVAILABLE",
            "prediction_instability": "UNAVAILABLE",
            "unsupported_inference": "NONE_DETECTED" if aligned else "DETECTED",
            "representation_drift": "RUNTIME_API_CONSTRAINT",
            "evidence_divergence": "ALIGNED" if aligned else "DIVERGENT",
        }
    return {
        "trace_id": trace_id,
        "items_total": len(rows),
        "measured": sum(1 for r in rows if r["status"] == MEASURED),
        "unavailable": sum(1 for r in rows if r["status"] == UNAVAILABLE),
        "raw_measurements": raw,
        "derived_indicators": derived,
        "directional": directional,
        "provenance_rule": "raw runtime measurements are never treated as proof of factual correctness",
    }
