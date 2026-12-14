"""End-to-end free-source ingestion for the LNG PIT fundamentals database.

Usage:
    .venv/bin/python pipeline/free_fundamental_ingestor.py --as-of 2026-12-13T00:00:00Z

The runner executes one concrete collector for every mandatory input in the
22-row ingestion matrix.  Collectors archive the exact bytes they parsed,
write point-in-time observations, and record ACCESS_CONSTRAINT or PIT_MISSING
when a free source cannot supply a required field.
"""

from __future__ import annotations

import argparse
import json
import sys
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import store  # noqa: E402
from pipeline.eia import (  # noqa: E402
    CrudeCollector,
    DemandCollector,
    LngExportsCollector,
    NglCollector,
    PowerBurnCollector,
    ProductionCollector,
    SpotPriceCollector,
    StorageCollector,
)
from pipeline.flows import (  # noqa: E402
    CanadaFlowCollector,
    EbbCollector,
    EuFlowCollector,
    MexicoFlowCollector,
)
from pipeline.market import (  # noqa: E402
    ContractSpecCollector,
    ForwardCurveCollector,
    SpaCollector,
    TollingCollector,
)
from pipeline.physical import (  # noqa: E402
    BogCollector,
    BunkerCollector,
    CanalCollector,
    CharterCollector,
    FleetSpecCollector,
    LngPropertyCollector,
    PortCollector,
    RegasCollector,
    VoyageCollector,
)
from pipeline.registry import INPUTS  # noqa: E402
from pipeline.upstream import DprBasinCollector, RigCountCollector  # noqa: E402
from pipeline.weather import DegreeDayCollector  # noqa: E402

COLLECTORS: tuple[type, ...] = (
    ContractSpecCollector,
    ForwardCurveCollector,
    SpaCollector,
    TollingCollector,
    FleetSpecCollector,
    LngPropertyCollector,
    ProductionCollector,
    DprBasinCollector,
    RigCountCollector,
    EbbCollector,
    CrudeCollector,
    NglCollector,
    PowerBurnCollector,
    DegreeDayCollector,
    DemandCollector,
    EuFlowCollector,
    CanadaFlowCollector,
    MexicoFlowCollector,
    LngExportsCollector,
    StorageCollector,
    SpotPriceCollector,
    CanalCollector,
    PortCollector,
    BunkerCollector,
    CharterCollector,
    VoyageCollector,
    BogCollector,
    RegasCollector,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_collector(collector_cls: type, db_path: str, as_of_utc: str) -> dict[str, Any]:
    conn = store.connect(db_path)
    collector = collector_cls()
    try:
        report = collector.run(conn, as_of_utc)
        counts = conn.execute(
            "SELECT COUNT(*) AS n FROM source_observations WHERE input_id = ?",
            (collector.INPUT_ID,),
        ).fetchone()
        artifacts = conn.execute(
            "SELECT COUNT(*) AS n FROM raw_artifacts WHERE input_id = ?",
            (collector.INPUT_ID,),
        ).fetchone()
        payload = report.as_dict()
        payload["observations_total"] = int(counts["n"])
        payload["artifacts_total"] = int(artifacts["n"])
        payload["collector"] = collector_cls.__name__
        return payload
    finally:
        conn.close()


def run_ingestion(
    db_path: str,
    as_of_utc: str,
    workers: int = 4,
    only: set[str] | None = None,
) -> dict[str, Any]:
    conn = store.connect(db_path)
    try:
        store.migrate(conn)
        store.seed_input_registry(conn)
        anchors = store.seed_reference_anchors(conn)
        run_id = store.start_collector_run(conn, as_of_utc=as_of_utc)
    finally:
        conn.close()

    selected = [c for c in COLLECTORS if only is None or c.INPUT_ID in only]
    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(
        max_workers=max(1, workers),
        mp_context=multiprocessing.get_context("forkserver"),
    ) as pool:
        futures = {
            pool.submit(_run_collector, collector_cls, db_path, as_of_utc): collector_cls
            for collector_cls in selected
        }
        for future in as_completed(futures):
            collector_cls = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:
                results.append(
                    {
                        "input_id": collector_cls.INPUT_ID,
                        "collector": collector_cls.__name__,
                        "status": "constrained",
                        "observations": 0,
                        "artifacts": 0,
                        "constraints": [
                            {
                                "error_code": "RUNNER_EXCEPTION",
                                "source_url": collector_cls.SOURCE_URL,
                                "detail": f"{type(exc).__name__}: {exc}",
                            }
                        ],
                        "detail": {"exception": f"{type(exc).__name__}: {exc}"},
                    }
                )

    results.sort(key=lambda row: (row["input_id"], row["collector"]))
    observed_inputs = {row["input_id"] for row in results}
    expected_inputs = {spec.input_id for spec in INPUTS}
    if only is not None:
        expected_inputs &= only
    missing = sorted(expected_inputs - observed_inputs)

    conn = store.connect(db_path)
    try:
        observations = conn.execute("SELECT COUNT(*) AS n FROM source_observations").fetchone()["n"]
        artifacts = conn.execute("SELECT COUNT(*) AS n FROM raw_artifacts").fetchone()["n"]
        constraints = conn.execute("SELECT COUNT(*) AS n FROM access_constraints").fetchone()["n"]
        metrics = conn.execute(
            "SELECT COUNT(DISTINCT metric_name) AS n FROM source_observations"
        ).fetchone()["n"]
        ok_inputs = sorted({row["input_id"] for row in results if row["status"] == "ok"})
        partial_inputs = sorted({row["input_id"] for row in results if row["status"] == "partial"})
        constrained_inputs = sorted(
            {row["input_id"] for row in results if row["status"] == "constrained"}
        )
        summary = {
            "run_id": run_id,
            "as_of_utc": as_of_utc,
            "finished_at": _utc_now(),
            "reference_anchors_seeded": anchors,
            "inputs_expected": len(expected_inputs),
            "inputs_observed": len(observed_inputs),
            "missing_inputs": missing,
            "inputs_ok": ok_inputs,
            "inputs_partial": partial_inputs,
            "inputs_constrained": constrained_inputs,
            "observations": int(observations),
            "artifacts": int(artifacts),
            "constraints": int(constraints),
            "distinct_metrics": int(metrics),
            "results": results,
        }
        status = "ok" if not missing and observations else "partial"
        store.finish_collector_run(
            conn,
            run_id=run_id,
            status=status,
            inputs_attempted=len(results),
            inputs_ok=len(ok_inputs),
            inputs_constrained=len(constrained_inputs),
            observations=int(observations),
            artifacts=int(artifacts),
            detail={"missing_inputs": missing, "partial_inputs": partial_inputs},
        )
    finally:
        conn.close()
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run all 22 free-source LNG collectors")
    parser.add_argument("--as-of", default=_utc_now(), help="PIT cutoff in ISO-8601 UTC")
    parser.add_argument("--db", default=str(store.DEFAULT_DB_PATH), help="SQLite database path")
    parser.add_argument("--workers", type=int, default=4, help="parallel collector count")
    parser.add_argument("--only", default="", help="comma-separated input IDs, e.g. INP-05,INP-11")
    parser.add_argument("--json-out", default=str(BASE_DIR / "data" / "ingestion_report.json"))
    args = parser.parse_args()

    only = {part.strip() for part in args.only.split(",") if part.strip()} or None
    summary = run_ingestion(args.db, args.as_of, args.workers, only)
    Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json_out).write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2, sort_keys=True))
    for row in summary["results"]:
        print(
            f"{row['input_id']:6} {row['collector']:24} {row['status']:11} "
            f"obs={row['observations']:4} artifacts={row['artifacts']:2} "
            f"constraints={len(row['constraints']):2}"
        )
    return 0 if not summary["missing_inputs"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
