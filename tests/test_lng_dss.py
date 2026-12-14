import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from db import store
from engine import contracts, knowledge, llm, reconcile_10_contracts, telemetry
from engine.contracts import REFERENCE_AS_OF
from pipeline import flows, upstream
from pipeline.registry import INPUTS
from service.lng_dss import _constraints, _resolve_as_of, app, build_payload

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "lng_pit_fundamentals.db"


@pytest.fixture(scope="module")
def conn():
    connection = store.connect(DB_PATH)
    store.migrate(connection)
    store.seed_input_registry(connection)
    store.seed_reference_anchors(connection)
    constraint_id = store.record_constraint(
        connection,
        input_id="INP-01",
        source_url="https://example.invalid/hermetic-fixture",
        error_code="TEST_FIXTURE",
        detail="module fixture constraint",
        attempted_at=REFERENCE_AS_OF,
    )
    yield connection
    with connection:
        connection.execute("DELETE FROM access_constraints WHERE constraint_id = ?", (constraint_id,))
    connection.close()


@pytest.fixture(scope="module")
def payload(conn):
    reconcile_10_contracts.value_all(conn, REFERENCE_AS_OF)
    return build_payload(REFERENCE_AS_OF)


def test_contract_specs_match_section_2():
    expected = {
        "NG": (10000.0, "MMBtu", 0.001),
        "MNG": (1000.0, "MMBtu", 0.001),
        "LNG": (10000.0, "MMBtu", 0.001),
        "GPF": (10000.0, "MMBtu", 0.001),
        "TFM": (1.0, "MW x hrs/mo", 0.005),
        "TTE": (10000.0, "MMBtu", 0.001),
        "M": (1000.0, "thm/day", 0.01),
        "JKM": (10000.0, "MMBtu", 0.005),
        "WAH": (2500.0, "MMBtu", 0.0001),
        "B": (1000.0, "bbl", 0.01),
    }
    assert set(contracts.CONTRACTS) == set(expected)
    for root, (size, unit, tick) in expected.items():
        spec = contracts.CONTRACTS[root]
        assert (spec.contract_size, spec.contract_size_unit, spec.tick_size) == (size, unit, tick)


def test_benchmark_identity_is_exact(conn):
    freight = reconcile_10_contracts.build_freight(conn, REFERENCE_AS_OF)
    fob = reconcile_10_contracts._fob_unit(3.715, freight)
    total = freight["fixed_freight"] + freight["bog_lost_mmbtu"] * fob
    unit = total / freight["delivered_mmbtu"]
    assert freight["cargo_mmbtu"] == 3869986
    assert freight["delivered_mmbtu"] == pytest.approx(3788582.1761226594, rel=1e-12)
    assert freight["bog_lost_mmbtu"] == pytest.approx(81403.82387734065, rel=1e-12)
    assert fob == pytest.approx(6.77225, abs=1e-12)
    assert total == pytest.approx(6066287.04625332, abs=1e-6)
    assert unit == pytest.approx(1.601202445729111, abs=1e-12)
    assert fob + unit == pytest.approx(8.37345244572911, abs=1e-12)


def test_feedgas_volume_uses_observed_multiplier(conn, monkeypatch):
    original = reconcile_10_contracts._physical

    def fake_physical(connection, metric, as_of_utc):
        observation = original(connection, metric, as_of_utc)
        if metric == "feedgas_multiplier":
            return {**observation, "value_numeric": 1.2}
        return observation

    monkeypatch.setattr(reconcile_10_contracts, "_physical", fake_physical)
    freight = reconcile_10_contracts.build_freight(conn, REFERENCE_AS_OF)
    assert freight["feedgas_mmbtu"] == round(freight["cargo_mmbtu"] * 1.2 / 100.0) * 100


def test_pit_filter_rejects_future_observation(conn):
    future = "2031-01-01T00:00:00Z"
    with conn:
        conn.execute(
            "INSERT INTO source_observations (obs_id, input_id, metric_name, entity_key, delivery_period,"
            " value_numeric, unit, published_at, available_at, retrieved_at, source_url, source_id, quality_flags)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "obs_future_test",
                "INP-01",
                "hh_forward_usd_mmbtu",
                "NG",
                "2027-SUM",
                999.0,
                "USD/MMBtu",
                future,
                future,
                future,
                "https://example.invalid/future",
                "TEST_FUTURE",
                "TEST",
            ),
        )
    picked = reconcile_10_contracts._pick(
        conn, "hh_forward_usd_mmbtu", REFERENCE_AS_OF, entity="NG", period="2027-SUM"
    )
    assert picked is not None
    assert picked["value_numeric"] != 999.0
    with conn:
        conn.execute("DELETE FROM source_observations WHERE obs_id = 'obs_future_test'")


def test_physical_prefers_observed_source_over_spec_reference(conn):
    metric = "probe_prefer_actual"
    rows = (
        ("obs_probe_spec", "INP-20", "SPEC_REFERENCE", "ALL", 1.0),
        ("obs_probe_actual", "INP-20", "INP-20", "Houston", 2.0),
    )
    with conn:
        for obs_id, input_id, source_id, entity, value in rows:
            conn.execute(
                "INSERT INTO source_observations (obs_id, input_id, metric_name, entity_key, delivery_period,"
                " value_numeric, unit, published_at, available_at, retrieved_at, source_url, source_id, quality_flags)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    obs_id,
                    input_id,
                    metric,
                    entity,
                    "ALL",
                    value,
                    "USD/MMBtu",
                    "2026-12-11T22:00:00Z",
                    "2026-12-11T22:00:00Z",
                    "2026-12-11T22:00:00Z",
                    "https://example.invalid/probe",
                    source_id,
                    "TEST",
                ),
            )
    try:
        picked = reconcile_10_contracts._physical(conn, metric, "2026-12-13T23:59:59Z")
        assert picked is not None
        assert picked["source_id"] == "INP-20"
        assert picked["value_numeric"] == 2.0
    finally:
        with conn:
            conn.execute(
                "DELETE FROM source_observations WHERE obs_id IN ('obs_probe_spec', 'obs_probe_actual')"
            )


def test_missing_published_at_is_conservatively_derived(conn):
    obs_id = store.record_observation(
        conn,
        input_id="INP-01",
        metric_name="published_fallback_probe",
        value_numeric=1.0,
        unit="USD/MMBtu",
        entity_key="TEST",
        available_at="2026-12-13T00:00:00Z",
        retrieved_at="2026-12-13T00:01:00Z",
        source_id="TEST_PUBLISHED_FALLBACK",
        source_url="https://example.invalid/published-fallback",
    )
    assert obs_id is not None
    row = conn.execute(
        "SELECT published_at, available_at, quality_flags FROM source_observations WHERE obs_id = ?",
        (obs_id,),
    ).fetchone()
    assert row["published_at"] == row["available_at"] == "2026-12-13T00:00:00Z"
    assert "PUBLISHED_AT_DERIVED_FROM_AVAILABLE" in json.loads(row["quality_flags"])
    with conn:
        conn.execute("DELETE FROM source_observations WHERE obs_id = ?", (obs_id,))


def test_provenance_exposes_all_pit_timestamps(conn):
    row = conn.execute(
        "SELECT obs_id FROM source_observations WHERE artifact_id IS NOT NULL LIMIT 1"
    ).fetchone()
    assert row is not None
    response = TestClient(app).get(f"/api/v1/provenance/{row['obs_id']}")
    assert response.status_code == 200
    body = response.json()
    for key in ("published_at", "available_at", "retrieved_at"):
        assert body["observation"][key]
    assert len(body["artifact"]["sha256"]) == 64


def test_twenty_rows_and_no_market_as_fundamental(conn):
    rows = reconcile_10_contracts.value_all(conn, REFERENCE_AS_OF, persist=False)
    assert len(rows) == 20
    assert len({row["contract_root"] for row in rows}) == 10
    missing_metric = {
        "NG": "breakeven-cost",
        "WAH": "pipe_tariff_usd_mmbtu",
        "B": "oil-indexed LNG slope",
    }
    for root in ("NG", "WAH", "B"):
        for row in [r for r in rows if r["contract_root"] == root]:
            assert row["fundamental_price"] is None
            assert row["fundamental_missing"]
            assert "PIT_MISSING" in row["fundamental_missing"]
            assert missing_metric[root] in row["fundamental_missing"]
            assert row["fundamental_missing"] in row["missing_inputs"]
            assert row["market_settle_price"] is not None
    for row in [r for r in rows if r["contract_root"] == "MNG"]:
        assert row["fundamental_price"] == row["market_settle_price"]
        assert row["alpha_spread_mmbtu"] == pytest.approx(0.0, abs=1e-12)
        assert "same Henry Hub marginal clearing" in row["lineage"]["model_basis"]
    jkm = next(r for r in rows if r["contract_root"] == "JKM" and r["contract_month"] == "2027-SUM")
    assert jkm["fundamental_price"] == pytest.approx(7.277448377275834, rel=1e-12)
    assert jkm["alpha_spread_mmbtu"] == pytest.approx(12.622551622724166, rel=1e-9)


def test_curve_regimes_follow_market_shape_not_cost_proxy(conn):
    rows = reconcile_10_contracts.value_all(conn, REFERENCE_AS_OF, persist=False)
    regimes = {row["contract_root"]: row["regime"] for row in rows}
    assert regimes["NG"] == "CONTANGO"
    assert regimes["MNG"] == "CONTANGO"
    assert regimes["LNG"] == "CONTANGO"
    assert regimes["GPF"] == "CONTANGO"
    for root in ("TFM", "TTE", "M", "JKM", "WAH", "B"):
        assert regimes[root] == "BACKWARDATION"
    for row in rows:
        assert row["lineage"]["cost_regime"] == row["cost_regime"]
    ng = next(row for row in rows if row["contract_root"] == "NG")
    assert ng["cost_regime"] == "INSUFFICIENT_PIT"
    tte = next(row for row in rows if row["contract_root"] == "TTE")
    assert tte["cost_regime"] == "SRMC"


def test_contract_registry_is_complete():
    assert len(contracts.CONTRACTS) == 10
    assert len(contracts.REFERENCE_ANCHORS) == 59
    assert contracts.REFERENCE_AS_OF == "2026-12-11T22:00:00Z"


def test_payload_has_required_eight_modules(payload):
    expected = [
        "End-to-End LNG Value-Chain & Margin Leakage Flow",
        "Interactive Maritime Route & Floating Storage Triangle Map",
        "Multi-Terminal Cargo Loading, Outage & Diversion Swimlane Timeline",
        "Basin Supply-Stack & Arbitrage Warning Matrix",
        "High-Density Telemetry & Feedgas Micro-Bar Heatmap",
        "Point-in-Time (PIT) Cargo Flow & Revision Lineage DAG",
        "Interactive Anomaly Callout & JSON Provenance Inspector",
        "Quantitative Alpha Risk & Tail-Probability Multi-Panel Grid",
    ]
    assert [module["name"] for module in payload["modules"]] == expected
    assert [module["module_id"] for module in payload["modules"]] == list(range(1, 9))
    assert all(module["status"] in {"OBSERVED", "PIT_MISSING", "ACCESS_CONSTRAINT"} for module in payload["modules"])


def test_every_rendered_data_object_carries_a_citation_payload(payload):
    required = {
        "metric_id",
        "as_of_utc",
        "alpha_spread_mmbtu",
        "regime",
        "vector_source_doc",
        "dss_fact",
    }
    cited = []

    def walk(value, path):
        if isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")
            return
        if not isinstance(value, dict):
            return
        citation = value.get("citation_payload")
        if citation is not None:
            assert set(citation) == required, path
            assert citation["regime"] in {"SRMC", "LRMC", "BOTTLENECK"}, path
            assert len(citation["dss_fact"].split()) <= 35, path
            cited.append(path)
        for key, item in value.items():
            if key not in {"citation_payload", "lineage"}:
                walk(item, f"{path}.{key}")

    for branch in (
        "contracts",
        "cargo",
        "inputs",
        "constraints",
        "chokepoints",
        "observations",
        "telemetry",
        "knowledge_graph",
        "value_chain",
        "matrix",
        "risk",
        "modules",
    ):
        walk(payload[branch], branch)
    assert len(cited) > 300
    assert all("dss_fact" in item["citation_payload"] for item in payload["contracts"])


def test_payload_carries_all_inputs_and_observations(payload):
    assert len(payload["inputs"]) == 22
    assert sum(item["constraints"] for item in payload["inputs"]) >= 1
    assert all(item["artifacts"] >= 0 for item in payload["inputs"])
    assert len(payload["observations"]) >= len(payload["inputs"])
    assert sum(item["observations"] for item in payload["inputs"]) == len(payload["observations"])
    assert payload["as_of_utc"] == REFERENCE_AS_OF
    for item in payload["inputs"]:
        assert item["status"] in {"OBSERVED", "ACCESS_CONSTRAINT", "PIT_MISSING"}
        assert item["observations"] >= 0
        assert item["constraints"] >= 0
        if item["observations"] == 0:
            assert item["status"] in {"ACCESS_CONSTRAINT", "PIT_MISSING"}
    assert payload["risk"]["status"] == "OBSERVED"
    assert payload["risk"]["sessions"] > 0


def test_constraints_respect_pit_cutoff(conn):
    future = "2099-01-01T00:00:00Z"
    constraint_id = store.record_constraint(
        conn,
        input_id="INP-01",
        source_url="https://example.invalid/future-constraint",
        error_code="FUTURE_FIXTURE",
        detail="must not leak into an earlier PIT view",
        attempted_at=future,
    )
    try:
        assert all(row["constraint_id"] != constraint_id for row in _constraints(conn, REFERENCE_AS_OF))
        assert any(row["constraint_id"] == constraint_id for row in _constraints(conn, future))
    finally:
        with conn:
            conn.execute("DELETE FROM access_constraints WHERE constraint_id = ?", (constraint_id,))


def test_payload_observation_lanes_respect_pit_cutoff(payload):
    cutoff = payload["as_of_utc"]
    assert payload["observations"]
    for row in payload["observations"]:
        assert row["available_at"] <= cutoff
    events = next(m for m in payload["modules"] if m["module_id"] == 3)["series"]["events"]
    assert events
    for row in events:
        assert row["available_at"] <= cutoff
    for row in payload["chokepoints"]:
        if row["available_at"] is not None:
            assert row["available_at"] <= cutoff


def test_telemetry_is_all_49_variables(payload):
    items = payload["telemetry"]["items"]
    assert len(items) == 49
    assert {item["variable_id"] for item in items} == {f"T{i:02d}" for i in range(1, 50)}
    assert payload["telemetry"]["measured"] + payload["telemetry"]["unavailable"] == 49
    for item in items:
        assert item["status"] in {"MEASURED", "UNAVAILABLE"}
        detail = json.loads(item["detail"])
        if item["status"] == "UNAVAILABLE":
            assert detail["constraint"]
            assert detail["reason"]
    assert telemetry.latest(store.connect(DB_PATH)) is not None


def test_logprob_metrics_measure_token_distribution_indicators():
    entries = [
        {
            "token": "alpha",
            "logprob": -0.2,
            "top_logprobs": [
                {"token": "alpha", "logprob": -0.2},
                {"token": "beta", "logprob": -2.0},
                {"token": "gamma", "logprob": -3.5},
            ],
        },
        {
            "token": "beta",
            "logprob": -0.4,
            "top_logprobs": [
                {"token": "alpha", "logprob": -0.3},
                {"token": "beta", "logprob": -0.4},
                {"token": "delta", "logprob": -2.8},
            ],
        },
        {
            "token": "delta",
            "logprob": -0.6,
            "top_logprobs": [
                {"token": "delta", "logprob": -0.6},
                {"token": "beta", "logprob": -1.1},
            ],
        },
    ]
    metrics = llm._logprob_metrics(entries)
    assert metrics["token_count"] == 3
    assert metrics["mean_logprob"] == pytest.approx(-0.4)
    assert metrics["perplexity"] == pytest.approx(math.exp(0.4))
    assert 0.0 < metrics["mean_entropy"] < math.log(3)
    assert 0.0 < metrics["mean_top1"] <= 1.0
    assert 0.0 < metrics["mean_margin"] <= 1.0
    assert metrics["rank_changes"] == 2
    assert metrics["distinct_top1"] == 2
    assert metrics["mean_js_divergence"] > 0.0


def test_barometer_separates_raw_measurements_from_derived_indicators(payload):
    barometer = payload["risk"]["barometer"]
    assert barometer["items_total"] == 49
    assert barometer["measured"] + barometer["unavailable"] == 49
    assert set(barometer["directional"]) >= {
        "uncertainty_trend",
        "prediction_instability",
        "unsupported_inference",
        "representation_drift",
        "evidence_divergence",
    }
    assert "never treated as proof" in barometer["provenance_rule"]
    assert all(item["category"] != "derived" for item in barometer["raw_measurements"])
    assert all(item["category"] == "derived" for item in barometer["derived_indicators"])


def test_telemetry_marks_explicit_runtime_constraints_unavailable(monkeypatch):
    monkeypatch.setattr(telemetry.store, "record_telemetry", lambda conn, **kwargs: None)
    emitted = telemetry.emit_trace(
        None,
        "trc_integrity",
        {
            "T48": {
                "status": telemetry.UNAVAILABLE,
                "detail": {"reason": "requires_second_perturbed_generation"},
            }
        },
    )
    item = next(row for row in emitted if row["item_id"] == "T48")
    assert item["status"] == telemetry.UNAVAILABLE
    assert item["detail"]["constraint"] == "RUNTIME_API_CONSTRAINT"
    assert item["detail"]["reason"] == "requires_second_perturbed_generation"


def test_archetypes_are_five_distinct_grounded_instructions(payload):
    assert len(payload["archetypes"]) == 5
    assert [item["code"] for item in payload["archetypes"]] == ["A", "B", "C", "D", "E"]
    prompts = [item["prompt"] for item in payload["archetypes"]]
    assert len(set(prompts)) == 5
    assert llm.archetype_for("terminal_utilization") == "A"
    assert llm.archetype_for("LNG") == "B"
    assert llm.archetype_for("WAH") == "C"
    assert llm.archetype_for("JKM") == "D"
    assert llm.archetype_for("revision_vintage") == "E"


def test_tooltip_context_uses_observed_physical_pit(conn, payload):
    from service import lng_dss

    context = lng_dss._context_for(payload, "terminal_utilization", conn)
    assert context["physical"]
    assert all(item["available_at"] <= payload["as_of_utc"] for item in context["physical"])
    assert any(
        "feedgas" in item["metric_name"] or "production" in item["metric_name"]
        for item in context["physical"]
    )
    assert context["pit"]["badges"]["total_inputs"] == 22
    assert context["historical_regimes"]
    from engine import llm

    compact = llm._compact_context(context)
    assert '"physical"' in compact
    assert "raw_measurements" not in compact
    assert len(compact) <= 7012


def test_tooltip_validator_accepts_required_fallback():
    fallback = {
        "regime_status": "PIT_MISSING",
        "causal_driver": "Insufficient physical telemetry",
        "quantified_impact": "No numeric estimate is emitted without an observed field.",
    }
    assert llm._valid(fallback)
    assert not llm._valid({"regime_status": "x"})


def test_tooltip_retries_transient_empty_model_output(conn, payload, monkeypatch):
    from service import lng_dss

    context = lng_dss._context_for(payload, "terminal_utilization", conn)
    attempts: list[int] = []

    def fake_call(context_text, archetype):
        attempts.append(len(attempts) + 1)
        if len(attempts) < 3:
            return {}, {}, 1.0, "stop", [], {}
        return (
            {
                "regime_status": "PHYSICAL_CONSTRAINT",
                "causal_driver": "Observed feedgas nominations remain below terminal capacity.",
                "quantified_impact": "The observed gap is bounded by the injected PIT context.",
            },
            {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "neurons": 0.2},
            1.0,
            "stop",
            [
                {
                    "token": "Observed",
                    "logprob": -0.1,
                    "top_logprobs": [
                        {"token": "Observed", "logprob": -0.1},
                        {"token": "The", "logprob": -2.4},
                    ],
                },
                {
                    "token": " feedgas",
                    "logprob": -0.2,
                    "top_logprobs": [
                        {"token": " feedgas", "logprob": -0.2},
                        {"token": " gas", "logprob": -1.8},
                    ],
                },
            ],
            {"available": True, "jaccard": 0.75, "numeric_delta": [], "regime_changed": False},
        )

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(llm, "cached_tooltip", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(llm.store, "record_usage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(llm.store, "cache_put", lambda *_args, **_kwargs: None)
    result = llm.generate_tooltip(conn, "terminal_utilization", context, payload["as_of_utc"])
    assert attempts == [1, 2, 3]
    assert result["generated_by"] == "cloudflare_workers_ai"
    assert result["cache_hit"] is False


def test_tooltip_guardrail_fallback_is_cached_for_fast_hover(conn, payload, monkeypatch):
    from service import lng_dss

    context = lng_dss._context_for(payload, "LNG", conn)
    isolated_as_of = "2099-01-01T00:00:00Z"
    calls: list[int] = []

    def failing_call(*_args, **_kwargs):
        calls.append(1)
        raise RuntimeError("invalid model output")

    monkeypatch.setattr(llm, "_call", failing_call)
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    first = llm.generate_tooltip(conn, "LNG", context, isolated_as_of)
    assert first["generated_by"] == "deterministic_guardrail"
    assert first["regime_status"] == "ACCESS_CONSTRAINT"
    assert len(calls) == 3

    monkeypatch.setattr(llm, "_call", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("cache miss")))
    second = llm.generate_tooltip(conn, "LNG", context, isolated_as_of)
    assert second["cache_hit"] is True
    assert second["generated_by"] == "deterministic_guardrail"
    conn.execute("DELETE FROM semantic_cache WHERE timestamp_bucket = '2099-01-01T00:00:00Z'")
    conn.commit()


def test_tooltip_cache_rejects_payload_from_another_as_of_in_same_hour(conn):
    first = "2099-02-01T00:00:00Z"
    second = "2099-02-01T00:30:00Z"
    cached = {
        "regime_status": "TIGHT",
        "causal_driver": "Observed feedgas pressure.",
        "quantified_impact": "Freight moved 0.10 USD/MMBtu.",
        "pit_badge": f"PIT: {first} | SRC: TEST",
    }
    store.cache_put(
        conn,
        cache_key=llm._tooltip_cache_key("LNG", first),
        cache_kind="tooltip",
        metric_id="LNG",
        timestamp_bucket=first[:13] + ":00:00Z",
        payload=cached,
        model=llm.MODEL,
        ttl_seconds=300,
    )
    assert llm.cached_tooltip(conn, "LNG", first) is not None
    assert llm.cached_tooltip(conn, "LNG", second) is None
    conn.execute("DELETE FROM semantic_cache WHERE timestamp_bucket = ?", (first[:13] + ":00:00Z",))
    conn.commit()


def test_cost_governor_is_below_five_dollars(conn):
    state = llm.budget_state(conn)
    assert state["cap_usd"] < 5.0
    assert state["target_usd"] <= 4.5
    assert state["spend_usd"] <= state["cap_usd"]
    assert state["model"] == "@cf/deepseek-ai/deepseek-v4.1-flash-1017"


def test_spec_evidence_sha256_matches_file(conn):
    spec = (ROOT / "PROJECT_REQUIREMENTS.md").read_bytes()
    digest = hashlib.sha256(spec).hexdigest()
    rows = conn.execute(
        "SELECT DISTINCT artifact_id FROM source_observations"
        " WHERE source_id = 'SPEC_REFERENCE' OR source_url = ?",
        (contracts.SPEC_LOCAL_URL,),
    ).fetchall()
    assert len(rows) == 1
    artifact = conn.execute(
        "SELECT sha256, local_path, source_url, http_status FROM raw_artifacts WHERE artifact_id = ?",
        (rows[0]["artifact_id"],),
    ).fetchone()
    assert artifact is not None
    assert artifact["sha256"] == digest
    assert artifact["source_url"] == contracts.SPEC_LOCAL_URL
    assert artifact["http_status"] is None
    assert (ROOT / artifact["local_path"]).exists()


def test_every_observation_links_a_raw_artifact(conn):
    missing = conn.execute(
        "SELECT obs_id, input_id, metric_name FROM source_observations WHERE artifact_id IS NULL"
    ).fetchall()
    assert missing == []
    spec_rows = conn.execute(
        "SELECT DISTINCT source_url FROM source_observations WHERE source_id = 'SPEC_REFERENCE'"
    ).fetchall()
    assert [row["source_url"] for row in spec_rows] == [contracts.SPEC_LOCAL_URL]


def test_parallel_evidence_context_returns_deterministic_citations(conn):
    knowledge.seed_knowledge(conn)
    queries = (
        "LNG arbitrage freight Panama boil-off Henry Hub JKM TTF basis",
        "terminal feedgas utilization ambient temperature AIS draft",
        "SRMC LRMC marginal cost merit order breakeven FOB DES",
    )
    first = knowledge.evidence_context_many(conn, queries, top_k=6, per_query=3, workers=3)
    second = knowledge.evidence_context_many(conn, queries, top_k=6, per_query=3, workers=3)
    assert first["queries"] == list(queries)
    assert first["chunks"]
    assert first["context_sha256"] == second["context_sha256"]
    assert [c["chunk_id"] for c in first["chunks"]] == [c["chunk_id"] for c in second["chunks"]]
    assert all(citation["vector_source_doc"] for citation in first["citations"])


def test_domain_corpus_is_indexed(conn):
    knowledge.seed_knowledge(conn)
    sources = {row["source_doc"] for row in conn.execute("SELECT DISTINCT source_doc FROM knowledge_docs")}
    assert any("domain_knowledge.md" in source for source in sources)
    assert "PROJECT_REQUIREMENTS.md#4" in sources
    assert "engine/reconcile_10_contracts.py#VALUATION_IDENTITY" in sources
    assert len(sources) == conn.execute("SELECT COUNT(*) FROM knowledge_docs").fetchone()[0]
    graph = knowledge.graph(conn)
    assert len(graph["nodes"]) >= 20
    assert len(graph["edges"]) >= 30


def test_energy_market_intelligence_library_is_queryable(conn):
    knowledge.seed_knowledge(conn)
    rows = conn.execute(
        "SELECT chunk_id, embedding, embedding_model, source_doc, section"
        " FROM energy_market_intelligence"
    ).fetchall()
    assert rows
    assert all(row["chunk_id"] and row["embedding"] and row["source_doc"] for row in rows)
    assert {row["embedding_model"] for row in rows} == {knowledge.EMBEDDING_MODEL}


def test_energy_market_intelligence_view_survives_reconnect(tmp_path):
    path = tmp_path / "intelligence.db"
    first = store.connect(path)
    store.migrate(first)
    knowledge.seed_knowledge(first)
    first.close()
    second = store.connect(path)
    count = second.execute("SELECT COUNT(*) FROM energy_market_intelligence").fetchone()[0]
    second.close()
    assert count > 0


def test_api_routes_and_favicon():
    client = TestClient(app)
    health = client.get("/healthz")
    assert health.status_code == 200
    latest = client.get("/api/v1/alpha-visuals/latest")
    assert latest.status_code == 200
    body = latest.json()
    assert body["as_of_utc"]
    assert body["vector_source_doc"]
    assert body["citations"] and all(item["vector_source_doc"] for item in body["citations"])
    assert len(body["modules"]) == 8
    assert body["telemetry"]["items_total"] == 49
    assert client.get("/favicon.ico").status_code == 204
    assert client.get("/api/v1/refresh/not-a-job").status_code == 404
    assert client.get("/").status_code == 200
    assert client.get("/api/v1/telemetry/latest").status_code == 200
    domain = client.get("/api/v1/knowledge/domain", params={"q": "cryogenic IOW enterprise risk VaR"})
    assert domain.status_code == 200
    assert domain.json()["hits"]
    assert all(hit["source_doc"] for hit in domain.json()["hits"])
    scheduling = client.get("/api/v1/knowledge/domain", params={"q": "NAESB EDI 874 VEE cash-out"})
    assert scheduling.status_code == 200
    assert any("Gas scheduling and settlement mechanics" == hit["title"] for hit in scheduling.json()["hits"])
    tail = client.get("/api/v1/knowledge/domain", params={"q": "GEV GPD Ornstein-Uhlenbeck CDD payout"})
    assert tail.status_code == 200
    assert any("Quantitative risk and weather" == hit["title"] for hit in tail.json()["hits"])


def test_refresh_defaults_to_current_utc(monkeypatch):
    from service import lng_dss as service

    class DeferredThread:
        def __init__(self, *args, **kwargs):
            self.args = args

        def start(self):
            return None

    monkeypatch.setattr(service.threading, "Thread", DeferredThread)
    monkeypatch.setattr(service, "_utc_now", lambda: "2026-12-13T19:30:00Z")
    with service._REFRESH_LOCK:
        service._REFRESH_ACTIVE = None
    try:
        response = TestClient(app).post("/api/v1/refresh", json={})
        assert response.status_code == 202
        assert response.json()["as_of_utc"] == "2026-12-13T19:30:00Z"
    finally:
        with service._REFRESH_LOCK:
            service._REFRESH_ACTIVE = None


def test_resolve_as_of_ignores_future_valuation_rows():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE contract_valuations (as_of_utc TEXT)")
    connection.executemany(
        "INSERT INTO contract_valuations (as_of_utc) VALUES (?)",
        [(REFERENCE_AS_OF,), ("2099-01-01T00:00:00Z",)],
    )
    try:
        assert _resolve_as_of(connection, None) == REFERENCE_AS_OF
        assert _resolve_as_of(connection, "2099-01-01T00:00:00Z") == "2099-01-01T00:00:00Z"
    finally:
        connection.close()


def test_resolve_as_of_prefers_latest_completed_run():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE contract_valuations (as_of_utc TEXT)")
    connection.execute(
        "CREATE TABLE collector_runs (run_id TEXT, as_of_utc TEXT, status TEXT, started_at TEXT, finished_at TEXT)"
    )
    connection.executemany(
        "INSERT INTO contract_valuations (as_of_utc) VALUES (?)",
        [("2026-12-13T23:59:59Z",), ("2026-12-13T22:31:33Z",)],
    )
    connection.executemany(
        "INSERT INTO collector_runs (run_id, as_of_utc, status, started_at, finished_at) VALUES (?, ?, 'ok', ?, ?)",
        [
            ("run_stale", "2026-12-13T23:59:59Z", "2026-12-13T14:54:17Z", "2026-12-13T14:57:05Z"),
            ("run_latest", "2026-12-13T22:31:33Z", "2026-12-13T22:31:33Z", "2026-12-13T22:35:42Z"),
        ],
    )
    try:
        assert _resolve_as_of(connection, None) == "2026-12-13T22:31:33Z"
    finally:
        connection.close()


def test_ui_has_eight_modules_and_five_archetypes():
    html = (ROOT / "web" / "lng_dss" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "web" / "lng_dss" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "lng_dss" / "styles.css").read_text(encoding="utf-8")
    assert len(re.findall(r'data-module="[1-8]"', html)) == 8
    assert len(re.findall(r'class="archetype-chip tooltip-target"', html)) == 5
    assert "waterfall" in html and "flow-map" in html and "swimlane" in html
    assert "/vendor/maplibre-gl.js" in html and "new maplibregl.Map" in js
    assert 'id="telemetry-canvas"' in html and 'getContext("2d")' in js
    worker = (ROOT / "web" / "lng_dss" / "telemetry-worker.js").read_text(encoding="utf-8")
    assert "transferControlToOffscreen" in js and "new Worker(\"/static/telemetry-worker.js" in js
    assert "self.onmessage" in worker and "getContext(\"2d\")" in worker
    assert "telemetry-heatmap" in html and "anomaly-canvas" in html
    assert "alpha-trajectory" in html and "tail-ridge" in html and "lattice" in html
    assert "hallucination-barometer" in html and "Observable Directional Hallucination Barometer" in html
    assert "renderBarometer" in js and "barometer-item" in css
    assert "source-registry-table" in html and "source-registry-summary" in html
    assert "renderSourceRegistry" in js and "data-input-id" in js
    assert ".source-table .source-status" in css
    assert "__LNG_DSS_READY__" in js
    assert "@media (max-width: 720px)" in css
    assert "https://cdn" not in html
    assert "domain-risk-drilldown" in js
    assert "data-risk-topic" in js
    for topic in ("containment", "iow", "ebor", "var", "evt-weather"):
        assert 'topic: "' + topic + '"' in js
    assert "TRADER RISK DRILLDOWN" in js
    assert "RUNTIME_API_CONSTRAINT" in js and "CONSTRAINT" in js
    assert '/api/v1/refresh/' in js and 'warm_tooltips: true' in js
    assert '.telemetry-cell[data-state="constraint"]' in css


def test_domain_knowledge_covers_section_7_topics():
    text = (ROOT / "knowledge" / "domain_knowledge.md").read_text(encoding="utf-8").lower()
    for term in (
        "9% nickel",
        "invar",
        "integrity operating window",
        "api 580",
        "iec 61511",
        "ebor",
        "etrm",
        "value-at-risk",
        "ornstein-uhlenbeck",
        "gumbel",
        "generalized pareto",
        "cdd_t",
        "naesb",
        "edi 807",
        "edi 874",
        "vee",
        "cash-out",
        "ferc order 587",
        "ft-1",
        "gev",
        "gpd",
        "cdd",
        "payout",
        "earnings-at-risk",
        "sire",
        "eu ets",
        "methane slip",
    ):
        assert term in text, f"Section 7 domain knowledge is missing {term}"


def test_all_22_inputs_have_a_free_source_registry():
    assert len(INPUTS) == 22
    assert [item.input_id for item in INPUTS] == [f"INP-{index:02d}" for index in range(1, 23)]
    inp05 = next(item for item in INPUTS if item.input_id == "INP-05")
    assert "eia.gov" in inp05.source_url
    assert "dpr-data.xlsx" in inp05.source_url


def test_entsog_collector_uses_the_documented_singular_endpoint():
    assert flows.ENTSOG_URL.endswith("/operationaldata")
    assert not flows.ENTSOG_URL.endswith("/operationaldatas")


def test_dpr_serial_month_rejects_invalid_values():
    assert upstream._serial_month("45444") == "2024-06"
    assert upstream._serial_month("") is None
    assert upstream._serial_month("not-a-date") is None
    assert upstream._serial_month("1") is None


def test_zero_stub_lint():
    files = [
        *sorted((ROOT / "engine").glob("*.py")),
        *sorted((ROOT / "pipeline").glob("*.py")),
        *sorted((ROOT / "db").glob("*.py")),
        *sorted((ROOT / "service").glob("*.py")),
        ROOT / "web" / "lng_dss" / "app.js",
        ROOT / "web" / "lng_dss" / "index.html",
        ROOT / "deploy" / "cloudflare_worker.js",
        ROOT / "migrations" / "0008_init_pit_tables.sql",
        ROOT / "migrations" / "migrate.py",
        ROOT / "scripts" / "run_scheduled_refresh.py",
        ROOT / "scripts" / "verify_lng_dss_ui.py",
        ROOT / "deploy" / "systemd" / "lng_dss.service",
        ROOT / "deploy" / "systemd" / "lng_dss_refresh.service",
        ROOT / "deploy" / "systemd" / "lng_dss_refresh.timer",
        ROOT / "tests" / "test_lng_dss.py",
        ROOT / "tests" / "test_scheduled_refresh.py",
    ]
    banned = [
        re.compile(r"\b" + "TO" + "DO" + r"\b"),
        re.compile(r"\b" + "FIX" + "ME" + r"\b"),
        re.compile("NotImplemented" + "Error"),
        re.compile(r"(?m)^\s*" + "pa" + "ss" + r"\s*$"),
        re.compile(r"(?m)^\s*" + r"\." * 3 + r"\s*$"),
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for pattern in banned:
            assert not pattern.search(text), f"{path.name} contains {pattern.pattern}"


def test_no_synthetic_vendor_proxy_tokens():
    files = [
        ROOT / "engine" / "llm.py",
        ROOT / "engine" / "knowledge.py",
        ROOT / "engine" / "reconcile_10_contracts.py",
        ROOT / "engine" / "telemetry.py",
        *sorted(path for path in (ROOT / "pipeline").glob("*.py") if path.name != "registry.py"),
        *sorted((ROOT / "service").glob("*.py")),
        *sorted((ROOT / "db").glob("*.py")),
        ROOT / "deploy" / "cloudflare_worker.js",
    ]
    banned = ("JKM=F", "PLATTS", "ARGUS", "WOODMAC", "SP_GLOBAL")
    for path in files:
        text = path.read_text(encoding="utf-8").upper()
        for token in banned:
            assert token not in text, f"{path.name} contains paid proxy {token}"
