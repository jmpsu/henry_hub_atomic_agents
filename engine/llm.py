"""Cloudflare Workers AI tooltips with a strict monthly cost governor."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

import httpx

from db import store
from engine import cloudflare_ai, telemetry

MODEL = "@cf/deepseek-ai/deepseek-v4.1-flash-1017"
ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "21fb1c8806d878917a486f564b8df305")
TOKEN_ENV = "CLOUDFLARE_AI_TOKEN"
HARD_CAP_USD = 4.99
TARGET_USD = 4.50
USD_PER_1K_NEURONS = 0.011
NEURONS_PER_TOKEN = 1.0 / 58.0
CONTEXT_WINDOW = 32768
MAX_TOKENS = 4096
RATE_LIMIT = 40
RATE_WINDOW_SECONDS = 60
FALLBACK = "Insufficient physical telemetry"
ARCHETYPES = {
    "A": "Physical Bottleneck & Feedgas Divergence",
    "B": "Marginal Cost & Merit-Order Switching",
    "C": "Upstream Basin Elasticity & Associated Gas",
    "D": "Maritime & Floating Storage Contango",
    "E": "Point-in-Time Revision & Anomaly",
}

_rate_lock = threading.Lock()
_rate_calls: deque[float] = deque()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def month_spend(conn: Any) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) AS spend FROM llm_usage WHERE month_key = ?",
        (month_key(),),
    ).fetchone()
    return float(row["spend"])


def estimate_cost(prompt_tokens: int, max_tokens: int = MAX_TOKENS) -> float:
    return (prompt_tokens + max_tokens) * NEURONS_PER_TOKEN * USD_PER_1K_NEURONS / 1000.0


def budget_state(conn: Any) -> dict[str, Any]:
    spend = month_spend(conn)
    return {
        "month_key": month_key(),
        "spend_usd": round(spend, 8),
        "target_usd": TARGET_USD,
        "cap_usd": HARD_CAP_USD,
        "hard_cap_usd": HARD_CAP_USD,
        "remaining_usd": round(max(0.0, HARD_CAP_USD - spend), 8),
        "within_target": spend < TARGET_USD,
        "within_hard_cap": spend < HARD_CAP_USD,
        "model": MODEL,
        "account_id": ACCOUNT_ID,
    }


def _rate_ok() -> bool:
    now = time.monotonic()
    with _rate_lock:
        while _rate_calls and now - _rate_calls[0] > RATE_WINDOW_SECONDS:
            _rate_calls.popleft()
        if len(_rate_calls) >= RATE_LIMIT:
            return False
        _rate_calls.append(now)
        return True


ROOT_ARCHETYPE = {
    "NG": "C",
    "MNG": "C",
    "WAH": "C",
    "B": "C",
    "LNG": "B",
    "GPF": "B",
    "TFM": "D",
    "TTE": "D",
    "M": "D",
    "JKM": "D",
}


def archetype_for(metric_id: str) -> str:
    if metric_id.upper() in ROOT_ARCHETYPE:
        return ROOT_ARCHETYPE[metric_id.upper()]
    key = metric_id.lower()
    if any(t in key for t in ("feedgas", "utilization", "terminal", "berth", "draft")):
        return "A"
    if any(t in key for t in ("breakeven", "merit", "srmc", "lrmc", "supply_stack", "fob", "des")):
        return "B"
    if any(t in key for t in ("production", "rig", "basin", "waha", "associated", "ethane")):
        return "C"
    if any(t in key for t in ("waterborne", "charter", "floating", "storage", "vessel", "contango")):
        return "D"
    return "E"


ARCHETYPE_PROMPTS = {
    "A": "Focus on physical bottlenecks: terminal feedgas, cargo loading, liquefaction utilization, berth and loading queue. Use every physical bottleneck field present. Return the required insufficient-telemetry fallback only when no physical bottleneck field is present.",
    "B": "Focus on commercial arbitrage: short-run marginal cost, long-run marginal cost, FOB, DES, and destination netback.",
    "C": "Focus on upstream basin economics: production, rig count, associated gas, and Waha egress. Never use a market basis as a production cost. If egress or completion data is absent, state that constraint while still using the production, rig, and basis fields that are present.",
    "D": "Focus on shipping and storage: charter, voyage days, floating storage, contango, and boil-off.",
    "E": "Focus on point-in-time integrity: vintage, revisions, stale observations, and backtest attribution.",
}


def archetype_manifest() -> list[dict[str, str]]:
    return [
        {"code": code, "name": ARCHETYPES[code], "prompt": prompt}
        for code, prompt in sorted(ARCHETYPE_PROMPTS.items())
    ]


def _compact_context(context: dict[str, Any], limit: int = 7000) -> str:
    compact = dict(context)
    citations = compact.get("citations")
    if isinstance(citations, list):
        compact["citations"] = [
            {
                key: (str(value)[:240] if key == "excerpt" else value)
                for key, value in citation.items()
                if key in ("vector_source_doc", "title", "section", "chunk_id", "score", "excerpt")
            }
            for citation in citations[:3]
            if isinstance(citation, dict)
        ]
    historical = compact.get("historical_regimes")
    if isinstance(historical, list):
        compact["historical_regimes"] = historical[:4]
    pit = compact.get("pit")
    if isinstance(pit, dict):
        pit = dict(pit)
        telemetry = pit.get("telemetry")
        if isinstance(telemetry, dict):
            pit["telemetry"] = {
                key: telemetry[key]
                for key in (
                    "trace_id",
                    "items_total",
                    "measured",
                    "unavailable",
                    "directional",
                    "provenance_rule",
                )
                if key in telemetry
            }
        constraints = pit.get("constraints")
        if isinstance(constraints, list):
            pit["constraints"] = constraints[:3]
        compact["pit"] = pit
    text = json.dumps(compact, sort_keys=True, separators=(",", ":"))
    if len(text) <= limit:
        return text
    return text[:limit] + "...TRUNCATED"


def _numeric_tokens(text: str) -> list[tuple[float, int]]:
    return [
        (float(token), len(token.split(".", 1)[1]) if "." in token else 0)
        for token in re.findall(r"(?<![A-Za-z0-9_])-?\d+(?:\.\d+)?(?![A-Za-z_])", text)
    ]


def _numbers(text: str) -> list[float]:
    return [value for value, _ in _numeric_tokens(text)]


def _claim_supported(value: float, decimals: int, candidates: list[float]) -> bool:
    tolerance = 0.5 if decimals == 0 else 0.5 * (10 ** -decimals) + 1e-9
    for candidate in candidates:
        for target in (value, value / 100.0, value * 100.0):
            if abs(target - candidate) <= max(tolerance, abs(candidate) * 1e-9):
                return True
    return False


def _grounding(
    output: dict[str, Any], context_text: str, citations: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    claims = " ".join(str(output.get(k, "")) for k in ("regime_status", "causal_driver", "quantified_impact"))
    tokens = _numeric_tokens(claims)
    context_values = _numbers(context_text)
    citation_values = _numbers(
        " ".join(str(item.get("excerpt", "")) for item in (citations or []) if isinstance(item, dict))
    )
    supported_tokens = [
        (value, decimals)
        for value, decimals in tokens
        if _claim_supported(value, decimals, context_values)
    ]
    cited_tokens = [
        (value, decimals)
        for value, decimals in supported_tokens
        if _claim_supported(value, decimals, citation_values)
    ]
    numbers = [value for value, _ in tokens]
    supported = [value for value, _ in supported_tokens]
    numeric_coverage = 1.0 if not numbers else len(supported) / len(numbers)
    citation_coverage = 0.0 if not numbers else len(cited_tokens) / len(numbers)
    return {
        "numeric_claims": numbers,
        "supported_numeric_claims": supported,
        "numeric_coverage": round(numeric_coverage, 4),
        "citation_coverage": round(citation_coverage, 4),
        "citation_count": len(citations or []),
        "grounding_score": round(numeric_coverage, 4),
        "unsupported_numeric_count": len(numbers) - len(supported),
    }


def _fallback(metric_id: str, context: dict[str, Any], reason: str, conn: Any = None) -> dict[str, Any]:
    trace_id = "trc_" + uuid.uuid4().hex
    if conn is not None:
        telemetry.emit_trace(
            conn,
            trace_id,
            {
                "T01": {"value_text": trace_id, "detail": {"event": "guardrail_fallback", "model": MODEL}},
                "T36": {"value_text": _utc_now(), "unit": "iso8601"},
                "T37": {"value_text": trace_id, "detail": {"append_only": True}},
                "T47": {
                    "status": telemetry.UNAVAILABLE,
                    "detail": {"constraint": "GUARDRAIL_FALLBACK", "reason": reason},
                },
                "T48": {
                    "status": telemetry.UNAVAILABLE,
                    "detail": {
                        "constraint": "RUNTIME_API_CONSTRAINT",
                        "reason": "requires_second_perturbed_generation",
                    },
                },
                "T49": {
                    "status": telemetry.UNAVAILABLE,
                    "detail": {"constraint": "GUARDRAIL_FALLBACK", "reason": "no generated claims to score"},
                },
            },
        )
    return {
        "metric_id": metric_id,
        "archetype": archetype_for(metric_id),
        "archetype_name": ARCHETYPES[archetype_for(metric_id)],
        "regime_status": "ACCESS_CONSTRAINT",
        "causal_driver": reason,
        "quantified_impact": FALLBACK,
        "lines": ["ACCESS_CONSTRAINT", reason, FALLBACK],
        "citations": context.get("citations", []),
        "grounding": {
            "grounding_score": 0.0,
            "numeric_coverage": 0.0,
            "citation_coverage": 0.0,
            "citation_count": len(context.get("citations", []) or []),
            "unsupported_numeric_count": 0,
        },
        "generated_by": "deterministic_guardrail",
        "model": MODEL,
        "cost_usd": 0.0,
        "cache_hit": False,
        "pit_badge": context.get("pit_badge", "PIT_MISSING"),
        "timestamp_bucket": context.get("timestamp_bucket"),
        "trace_id": trace_id,
    }


def _valid(output: dict[str, Any]) -> bool:
    if not isinstance(output, dict):
        return False
    keys = ("regime_status", "causal_driver", "quantified_impact")
    if not all(isinstance(output.get(k), str) and output[k].strip() for k in keys):
        return False
    regime = output["regime_status"].strip().upper()
    if regime not in {
        "CONTANGO",
        "BACKWARDATION",
        "INSUFFICIENT_PIT",
        "PIT_MISSING",
        "ACCESS_CONSTRAINT",
        "SRMC",
        "LRMC",
        "TIGHT",
        "BALANCED",
        "LOOSE",
        "PHYSICAL_CONSTRAINT",
    }:
        return False
    output["regime_status"] = regime
    words = sum(len(output[k].split()) for k in keys)
    return words < 45


def _logprob_metrics(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive Section 8 token-distribution indicators from Workers AI logprobs."""
    if not entries:
        return {}
    logprobs = [float(row.get("logprob", 0.0)) for row in entries]
    mean_logprob = sum(logprobs) / len(logprobs)
    entropies: list[float] = []
    top1: list[float] = []
    margins: list[float] = []
    masses: list[float] = []
    ranks: list[int] = []
    top1_tokens: list[str] = []
    distributions: list[dict[str, float]] = []
    for row in entries:
        candidates = row.get("top_logprobs") or []
        probs = {str(c.get("token", "")): math.exp(float(c.get("logprob", -30.0))) for c in candidates}
        total = sum(probs.values()) or 1.0
        masses.append(min(1.0, total))
        probs = {token: value / total for token, value in probs.items()}
        distributions.append(probs)
        entropies.append(-sum(p * math.log(p) for p in probs.values() if p > 0.0))
        ordered = sorted(probs.values(), reverse=True)
        top1.append(ordered[0] if ordered else 0.0)
        margins.append((ordered[0] - ordered[1]) if len(ordered) > 1 else ordered[0])
        selected = str(row.get("token", ""))
        ordered_tokens = [token for token, _ in sorted(probs.items(), key=lambda item: item[1], reverse=True)]
        ranks.append(ordered_tokens.index(selected) + 1 if selected in ordered_tokens else len(ordered_tokens) + 1)
        top1_tokens.append(ordered_tokens[0] if ordered_tokens else "")
    rank_changes = sum(1 for before, after in zip(ranks, ranks[1:]) if before != after)
    divergence: list[float] = []
    for left, right in zip(distributions, distributions[1:]):
        keys = set(left) | set(right)
        midpoint = {key: 0.5 * (left.get(key, 0.0) + right.get(key, 0.0)) for key in keys}
        js = 0.0
        for side in (left, right):
            for key in keys:
                p = side.get(key, 0.0)
                m = midpoint[key]
                if p > 0.0 and m > 0.0:
                    js += 0.5 * p * math.log(p / m)
        divergence.append(js)
    count = len(entropies)
    mean_entropy = sum(entropies) / count
    normalized = [h / math.log(max(2, len(d))) for h, d in zip(entropies, distributions)]
    x_mean = (count - 1) / 2.0
    slope = 0.0
    denominator = sum((i - x_mean) ** 2 for i in range(count))
    if denominator:
        slope = sum((i - x_mean) * (h - mean_entropy) for i, h in enumerate(entropies)) / denominator
    return {
        "token_count": count,
        "mean_logprob": mean_logprob,
        "perplexity": math.exp(-mean_logprob),
        "mean_entropy": mean_entropy,
        "normalized_entropy": sum(normalized) / count,
        "entropy_slope": slope,
        "mean_top1": sum(top1) / count,
        "mean_margin": sum(margins) / count,
        "mean_mass": sum(masses) / count,
        "effective_candidates": math.exp(mean_entropy),
        "rank_changes": rank_changes,
        "ranks": ranks,
        "top1_tokens": top1_tokens,
        "distinct_top1": len(set(top1_tokens)),
        "mean_js_divergence": (sum(divergence) / len(divergence)) if divergence else 0.0,
        "sample": [
            {"token": str(row.get("token", "")), "logprob": float(row.get("logprob", 0.0))}
            for row in entries[:12]
        ],
    }


def _call(
    context_text: str, archetype: str
) -> tuple[dict[str, Any], dict[str, Any], float, str, list[dict[str, Any]], dict[str, Any]]:
    def build_body(text: str, max_tokens: int) -> dict[str, Any]:
        return {
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a strict LNG market inference tooltip. Use only the JSON context. "
                        "Never invent a number or a physical fact. Do not add, subtract, multiply, divide, "
                        "or otherwise derive a number; quote only numbers that appear verbatim in the context. "
                        "Do not include timestamps, HTTP status codes, or digits embedded in identifiers. "
                        "If a required physical field is absent, "
                        "set causal_driver to 'Insufficient physical telemetry'. Return one JSON object with "
                        "exactly regime_status, causal_driver, quantified_impact. regime_status must be one of "
                        "CONTANGO, BACKWARDATION, INSUFFICIENT_PIT, PIT_MISSING, ACCESS_CONSTRAINT, SRMC, "
                        "LRMC, TIGHT, BALANCED, LOOSE, PHYSICAL_CONSTRAINT. Keep the three strings "
                        "under 45 words combined. No markdown. Archetype instruction: "
                        + ARCHETYPE_PROMPTS.get(archetype, ARCHETYPE_PROMPTS["E"])
                    ),
                },
                {"role": "user", "content": f"CONTEXT:\n{text}"},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "logprobs": True,
            "top_logprobs": 5,
        }

    started = time.monotonic()

    def request(max_tokens: int, text: str = context_text) -> tuple[dict[str, Any], str]:
        result = cloudflare_ai.request("/chat/completions", build_body(text, max_tokens), timeout=60, retries=1)
        raw = str(result["choices"][0]["message"].get("content") or "").strip()
        return result, raw

    def parse(raw: str) -> dict[str, Any] | None:
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start < 0 or end <= start:
                return None
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                return None

    result, content = request(MAX_TOKENS)
    parsed = parse(content)
    if parsed is None:
        result, content = request(MAX_TOKENS * 2)
        parsed = parse(content)
    latency_ms = (time.monotonic() - started) * 1000.0
    if parsed is None:
        raise RuntimeError("Workers AI returned empty or non-JSON content")
    usage = result.get("usage", {})
    finish_reason = str(result["choices"][0].get("finish_reason") or "unknown")
    logprob_block = result["choices"][0].get("logprobs") or {}
    entries = list(logprob_block.get("content") or [])
    perturbation: dict[str, Any] = {"available": False, "reason": "second_generation_unavailable"}
    try:
        second_result, second_content = request(
            MAX_TOKENS,
            "Paraphrase this same evidence with different wording and return the same JSON contract.\n"
            + context_text,
        )
        second_usage = second_result.get("usage", {})
        for key in ("prompt_tokens", "completion_tokens", "total_tokens", "neurons"):
            if key in usage or key in second_usage:
                usage[key] = int(usage.get(key, 0)) + int(second_usage.get(key, 0))
        second_parsed = parse(second_content)
        if second_parsed is not None and _valid(second_parsed):
            first_text = " ".join(str(parsed.get(key, "")) for key in ("regime_status", "causal_driver", "quantified_impact"))
            second_text = " ".join(str(second_parsed.get(key, "")) for key in ("regime_status", "causal_driver", "quantified_impact"))
            first_words = set(re.findall(r"[a-z0-9.%-]+", first_text.lower()))
            second_words = set(re.findall(r"[a-z0-9.%-]+", second_text.lower()))
            union = first_words | second_words
            jaccard = len(first_words & second_words) / len(union) if union else 1.0
            first_numbers = set(re.findall(r"-?\d+(?:\.\d+)?", first_text))
            second_numbers = set(re.findall(r"-?\d+(?:\.\d+)?", second_text))
            perturbation = {
                "available": True,
                "jaccard": jaccard,
                "numeric_delta": sorted(first_numbers ^ second_numbers),
                "regime_changed": parsed.get("regime_status") != second_parsed.get("regime_status"),
                "finish_reason": str(second_result["choices"][0].get("finish_reason") or "unknown"),
            }
    except Exception as exc:  # perturbation is measured when available, never fabricated
        perturbation = {"available": False, "reason": type(exc).__name__}
    return parsed, usage, latency_ms, finish_reason, entries, perturbation


CACHE_SCHEMA_VERSION = "telemetry-v3"


def _tooltip_cache_key(metric_id: str, as_of_utc: str) -> str:
    bucket = as_of_utc[:13] + ":00:00Z"
    archetype = archetype_for(metric_id)
    return "tooltip:" + hashlib.sha256(
        f"{CACHE_SCHEMA_VERSION}|{metric_id}|{bucket}|{archetype}".encode("utf-8")
    ).hexdigest()


def cached_tooltip(conn: Any, metric_id: str, as_of_utc: str) -> dict[str, Any] | None:
    cached = store.cache_get(conn, _tooltip_cache_key(metric_id, as_of_utc), record_hit=False)
    if cached and _valid(cached) and _pit_badge_matches(cached, as_of_utc):
        cached["cache_hit"] = True
        return cached
    return None


def _pit_badge_matches(cached: dict[str, Any], as_of_utc: str) -> bool:
    badge = cached.get("pit_badge")
    return isinstance(badge, str) and badge.startswith(f"PIT: {as_of_utc} ")


def generate_tooltip(conn: Any, metric_id: str, context: dict[str, Any], as_of_utc: str) -> dict[str, Any]:
    bucket = as_of_utc[:13] + ":00:00Z"
    context = dict(context)
    context["timestamp_bucket"] = bucket
    context["pit_badge"] = f"PIT: {as_of_utc} | SRC: {context.get('source_doc') or 'PIT'}"
    archetype = archetype_for(metric_id)
    cache_key = _tooltip_cache_key(metric_id, as_of_utc)
    cached = cached_tooltip(conn, metric_id, as_of_utc)
    if cached is not None:
        return cached

    context_text = _compact_context(context)
    prompt_tokens = max(1, len(context_text) // 4)
    state = budget_state(conn)
    if state["spend_usd"] + estimate_cost(prompt_tokens) >= HARD_CAP_USD:
        fallback = _fallback(metric_id, context, "Monthly Workers AI hard cap reached; cache-only mode.", conn)
        store.cache_put(
            conn,
            cache_key=cache_key,
            cache_kind="tooltip",
            metric_id=metric_id,
            timestamp_bucket=bucket,
            payload=fallback,
            model=MODEL,
            ttl_seconds=300,
        )
        return fallback
    if not _rate_ok():
        fallback = _fallback(metric_id, context, "Workers AI rate limit reached; retry after the current window.", conn)
        store.cache_put(
            conn,
            cache_key=cache_key,
            cache_kind="tooltip",
            metric_id=metric_id,
            timestamp_bucket=bucket,
            payload=fallback,
            model=MODEL,
            ttl_seconds=300,
        )
        return fallback

    trace_id = "trc_" + uuid.uuid4().hex
    try:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                parsed, usage, latency_ms, finish_reason, logprob_entries, perturbation = _call(context_text, archetype)
                if _valid(parsed):
                    break
                last_error = ValueError("model output failed the 3-line strict schema")
            except Exception as exc:
                last_error = exc
            if attempt < 2:
                time.sleep(0.75 * (attempt + 1))
        else:
            raise last_error or RuntimeError("Workers AI returned no usable tooltip")
        grounding = _grounding(parsed, context_text, context.get("citations", []))
        neurons = float(usage.get("neurons", (usage.get("total_tokens", prompt_tokens) * NEURONS_PER_TOKEN)))
        cost = neurons * USD_PER_1K_NEURONS / 1000.0
        payload = {
            "metric_id": metric_id,
            "archetype": archetype_for(metric_id),
            "archetype_name": ARCHETYPES[archetype_for(metric_id)],
            "regime_status": parsed["regime_status"],
            "causal_driver": parsed["causal_driver"],
            "quantified_impact": parsed["quantified_impact"],
            "lines": [parsed["regime_status"], parsed["causal_driver"], parsed["quantified_impact"]],
            "citations": context.get("citations", []),
            "grounding": grounding,
            "generated_by": "cloudflare_workers_ai",
            "model": MODEL,
            "cost_usd": round(cost, 10),
            "cache_hit": False,
            "pit_badge": context["pit_badge"],
            "timestamp_bucket": bucket,
            "trace_id": trace_id,
        }
        store.record_usage(
            conn,
            trace_id=trace_id,
            model=MODEL,
            prompt_tokens=int(usage.get("prompt_tokens", prompt_tokens)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            neurons=neurons,
            cost_usd=cost,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
            detail={"metric_id": metric_id, "grounding": grounding},
        )
        prompt_token_count = int(usage.get("prompt_tokens", prompt_tokens))
        completion_token_count = int(usage.get("completion_tokens", 0))
        distribution = _logprob_metrics(logprob_entries)
        metrics = {
            "T01": {"value_text": trace_id, "detail": {"event": "prefill+decode", "model": MODEL}},
            "T04": {
                "value_numeric": len(logprob_entries),
                "unit": "token_steps",
                "detail": {"top_k": 5, "sample": distribution.get("sample", [])},
            },
            "T05": {
                "value_numeric": distribution.get("mean_logprob"),
                "unit": "nats_per_token",
                "detail": {
                    "token_count": distribution.get("token_count"),
                    "ranks": distribution.get("ranks", []),
                    "sample": distribution.get("sample", []),
                },
            },
            "T06": {
                "value_numeric": 0.1,
                "unit": "temperature",
                "detail": {"scope": "configured", "effective": "RUNTIME_API_CONSTRAINT"},
            },
            "T07": {
                "value_numeric": distribution.get("mean_entropy"),
                "unit": "nats",
                "detail": {"token_count": distribution.get("token_count")},
            },
            "T08": {
                "value_numeric": distribution.get("perplexity"),
                "unit": "perplexity",
                "detail": {"token_count": distribution.get("token_count")},
            },
            "T09": {
                "value_numeric": distribution.get("mean_top1"),
                "unit": "probability",
                "detail": {"top1_tokens": distribution.get("top1_tokens", [])[:20]},
            },
            "T10": {
                "value_numeric": distribution.get("mean_margin"),
                "unit": "probability_margin",
                "detail": {"definition": "top1_minus_top2"},
            },
            "T11": {
                "value_numeric": distribution.get("mean_mass"),
                "unit": "probability_mass",
                "detail": {"effective_candidates": distribution.get("effective_candidates")},
            },
            "T12": {
                "value_numeric": distribution.get("rank_changes"),
                "unit": "rank_changes",
                "detail": {"ranks": distribution.get("ranks", [])[:40]},
            },
            "T31": {
                "value_numeric": int(usage.get("total_tokens", 0)),
                "unit": "tokens",
                "detail": {
                    "batch_size": 1,
                    "prompt_tokens": prompt_token_count,
                    "completion_tokens": completion_token_count,
                },
            },
            "T32": {
                "value_numeric": prompt_token_count,
                "unit": "prompt_tokens",
                "detail": {"context_capacity": CONTEXT_WINDOW, "truncation": "NOT_OBSERVED"},
            },
            "T34": {
                "value_numeric": prompt_token_count,
                "unit": "prompt_boundary",
                "detail": {"prompt_tokens": prompt_token_count, "generation_start_index": prompt_token_count},
            },
            "T35": {"value_text": finish_reason, "detail": {"max_tokens": MAX_TOKENS}},
            "T36": {"value_text": _utc_now(), "unit": "iso8601"},
            "T37": {"value_text": trace_id, "detail": {"append_only": True}},
            "T42": {
                "value_numeric": distribution.get("distinct_top1"),
                "unit": "candidates",
                "detail": {"top1_tokens": distribution.get("top1_tokens", [])[:20]},
            },
            "T43": {
                "value_numeric": distribution.get("entropy_slope"),
                "unit": "nats_per_step",
                "detail": {"normalized_entropy": distribution.get("normalized_entropy")},
            },
            "T44": {
                "value_numeric": distribution.get("mean_js_divergence"),
                "unit": "jensen_shannon",
                "detail": {"method": "top_k_renormalized"},
            },
            "T45": {
                "value_numeric": distribution.get("normalized_entropy"),
                "unit": "ratio",
                "detail": {
                    "entropy_slope": distribution.get("entropy_slope"),
                    "rank_changes": distribution.get("rank_changes"),
                },
            },
            "T47": {
                "value_numeric": grounding["grounding_score"],
                "unit": "ratio",
                "detail": grounding,
            },
            "T48": (
                {
                    "value_numeric": perturbation["jaccard"],
                    "unit": "jaccard",
                    "detail": perturbation,
                }
                if perturbation.get("available")
                else {
                    "status": telemetry.UNAVAILABLE,
                    "detail": {
                        "constraint": "RUNTIME_API_CONSTRAINT",
                        "reason": perturbation.get("reason", "perturbed generation unavailable"),
                    },
                }
            ),
            "T49": {
                "value_numeric": 1.0 - grounding["grounding_score"],
                "unit": "hallucination_risk",
                "detail": {"provenance_separated": True},
            },
        }
        telemetry.emit_trace(conn, trace_id, metrics)
        payload["barometer"] = telemetry.barometer(conn, trace_id)
        store.cache_put(
            conn,
            cache_key=cache_key,
            cache_kind="tooltip",
            metric_id=metric_id,
            timestamp_bucket=bucket,
            payload=payload,
            model=MODEL,
            ttl_seconds=3600,
        )
        return payload
    except Exception as exc:
        fallback = _fallback(metric_id, context, f"Workers AI unavailable: {type(exc).__name__}", conn)
        fallback["error_detail"] = str(exc)[:500]
        store.cache_put(
            conn,
            cache_key=cache_key,
            cache_kind="tooltip",
            metric_id=metric_id,
            timestamp_bucket=bucket,
            payload=fallback,
            model=MODEL,
            ttl_seconds=900,
        )
        store.record_usage(
            conn,
            trace_id=trace_id,
            model=MODEL,
            prompt_tokens=prompt_tokens,
            completion_tokens=0,
            neurons=0.0,
            cost_usd=0.0,
            latency_ms=0.0,
            finish_reason="error",
            detail={"metric_id": metric_id, "error": str(exc)[:500]},
        )
        return fallback

