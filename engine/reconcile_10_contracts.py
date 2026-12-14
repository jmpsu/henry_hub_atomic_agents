"""Deterministic PIT valuation for the ten mandatory forward contracts.

Every number comes from source_observations with available_at <= as_of_utc.
The solver writes one row per contract and season into contract_valuations and
emits a machine-readable lineage map for the API provenance drawer.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import store  # noqa: E402
from engine.contracts import CONTRACTS, REFERENCE_AS_OF  # noqa: E402

SOLVER_VERSION = "lng-bottom-up-1.0.0"
SEASONS = (("2027-SUM", "2027-07"), ("2028-WIN", "2028-01"))
PHYSICAL_METRICS = (
    "cargo_nominal_m3",
    "cargo_max_loading_pct",
    "lng_mmbtu_per_m3",
    "tolling_usd_mmbtu",
    "feedgas_multiplier",
    "voyage_days_laden",
    "voyage_days_ballast",
    "charter_rate_usd_day",
    "bunker_vlsfo_usd_mt",
    "bunker_burn_mt_day",
    "canal_fee_roundtrip_usd",
    "port_charges_roundtrip_usd",
    "bog_rate_per_day",
    "regas_usd_mmbtu",
    "fx_eur_usd",
    "fx_gbp_usd",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pick(
    conn: Any,
    metric: str,
    as_of_utc: str,
    *,
    entity: str | None = None,
    period: str | None = None,
    fallback_period: str | None = None,
    exclude_source: str | None = None,
) -> dict[str, Any] | None:
    clauses = ["o.metric_name = ?", "o.available_at <= ?"]
    params: list[Any] = [metric, as_of_utc]
    if entity is not None:
        clauses.append("o.entity_key = ?")
        params.append(entity)
    if exclude_source is not None:
        clauses.append("o.source_id != ?")
        params.append(exclude_source)
    if period is not None:
        clauses.append("(o.delivery_period = ? OR o.delivery_period IS NULL)")
        params.append(period)
    order = "o.available_at DESC, o.retrieved_at DESC"
    if period is not None:
        order = "CASE WHEN o.delivery_period = ? THEN 0 ELSE 1 END, " + order
        params.append(period)
    row = conn.execute(
        "SELECT o.*, a.sha256, a.local_path, a.source_url AS artifact_source_url"
        " FROM source_observations o LEFT JOIN raw_artifacts a ON a.artifact_id = o.artifact_id"
        f" WHERE {' AND '.join(clauses)} ORDER BY {order} LIMIT 1",
        params,
    ).fetchone()
    if row:
        return dict(row)
    if fallback_period and period != fallback_period:
        return _pick(
            conn,
            metric,
            as_of_utc,
            entity=entity,
            period=fallback_period,
            exclude_source=exclude_source,
        )
    return None


def _physical(conn: Any, metric: str, as_of_utc: str) -> dict[str, Any] | None:
    # Prefer a real ingested observation over the spec's reference anchor.  The
    # anchor remains the fallback only when no free source has published a PIT
    # value yet; otherwise the solver would silently ignore fresher evidence.
    return (
        _pick(conn, metric, as_of_utc, entity="ALL", exclude_source="SPEC_REFERENCE")
        or _pick(conn, metric, as_of_utc, exclude_source="SPEC_REFERENCE")
        or _pick(conn, metric, as_of_utc, entity="ALL")
        or _pick(conn, metric, as_of_utc)
    )


def _lineage(obs: dict[str, Any] | None) -> dict[str, Any] | None:
    if not obs:
        return None
    return {
        "obs_id": obs["obs_id"],
        "metric": obs["metric_name"],
        "value": obs["value_numeric"],
        "unit": obs["unit"],
        "entity_key": obs.get("entity_key"),
        "delivery_period": obs.get("delivery_period"),
        "available_at": obs["available_at"],
        "source_id": obs.get("source_id"),
        "source_url": obs.get("source_url"),
        "artifact_id": obs.get("artifact_id"),
        "sha256": obs.get("sha256"),
        "quality_flags": json.loads(obs.get("quality_flags") or "[]"),
    }


def _need(obs: dict[str, Any] | None, name: str, missing: list[str]) -> float:
    if obs is None or obs.get("value_numeric") is None:
        missing.append(name)
        return 0.0
    return float(obs["value_numeric"])


def build_freight(conn: Any, as_of_utc: str) -> dict[str, Any]:
    missing: list[str] = []
    vals: dict[str, float] = {}
    lineage: dict[str, Any] = {}
    for metric in PHYSICAL_METRICS:
        obs = _physical(conn, metric, as_of_utc)
        vals[metric] = _need(obs, metric, missing)
        lineage[metric] = _lineage(obs)

    vol_m3 = vals["cargo_nominal_m3"] * vals["cargo_max_loading_pct"]
    cargo_mmbtu = round(vol_m3 * vals["lng_mmbtu_per_m3"])
    feedgas_mmbtu = round(cargo_mmbtu * vals["feedgas_multiplier"] / 100.0) * 100
    delivered_mmbtu = cargo_mmbtu * (1.0 - vals["bog_rate_per_day"]) ** vals["voyage_days_laden"]
    bog_lost = cargo_mmbtu - delivered_mmbtu
    charter = (vals["voyage_days_laden"] + vals["voyage_days_ballast"]) * vals["charter_rate_usd_day"]
    bunker = (
        (vals["voyage_days_laden"] + vals["voyage_days_ballast"])
        * vals["bunker_burn_mt_day"]
        * vals["bunker_vlsfo_usd_mt"]
    )
    fixed_freight = charter + bunker + vals["canal_fee_roundtrip_usd"] + vals["port_charges_roundtrip_usd"]
    return {
        "values": vals,
        "lineage": lineage,
        "missing": missing,
        "vol_m3": vol_m3,
        "cargo_mmbtu": cargo_mmbtu,
        "feedgas_mmbtu": feedgas_mmbtu,
        "delivered_mmbtu": delivered_mmbtu,
        "bog_lost_mmbtu": bog_lost,
        "charter_cost_total": charter,
        "bunker_cost_total": bunker,
        "fixed_freight": fixed_freight,
    }


def _fob_unit(hh: float, freight: dict[str, Any]) -> float:
    return freight["values"]["feedgas_multiplier"] * hh + freight["values"]["tolling_usd_mmbtu"]


def _freight_unit(freight: dict[str, Any], fob_unit: float) -> float:
    bog_opportunity = freight["bog_lost_mmbtu"] * fob_unit
    total = freight["fixed_freight"] + bog_opportunity
    return total / freight["delivered_mmbtu"]


def _quote_to_usd(root: str, value: float, unit: str, freight: dict[str, Any]) -> float | None:
    if unit == "USD/MMBtu":
        return value
    if root == "TFM" and unit == "EUR/MWh":
        return value * freight["values"]["fx_eur_usd"] / 3.41214
    if root == "M" and unit == "GBP/therm":
        return value * freight["values"]["fx_gbp_usd"] / 0.10
    return None


def _market(
    conn: Any, contract: Any, season_month: str, fallback_month: str, as_of_utc: str
) -> dict[str, Any] | None:
    return _pick(
        conn,
        contract.market_metric,
        as_of_utc,
        entity=contract.market_entity,
        period=season_month,
        fallback_period=fallback_month,
    )


def _regime(root: str, summer: float | None, winter: float | None) -> str:
    if summer is None or winter is None:
        return "INSUFFICIENT_PIT"
    if abs(winter - summer) <= max(0.005, abs(summer) * 0.005):
        return "FLAT"
    if winter > summer:
        return "CONTANGO"
    return "BACKWARDATION"


def _cost_regime(market: float | None, fundamental: float | None) -> str:
    """Classify whether the market clears short-run or long-run marginal cost.

    A market at or above the full bottom-up replacement cost supports short-run
    utilisation; a market below it only clears long-run capacity economics.
    Missing either leg is reported as insufficient PIT, never guessed.
    """
    if market is None or fundamental is None:
        return "INSUFFICIENT_PIT"
    return "SRMC" if market >= fundamental else "LRMC"


def _fundamental(
    root: str,
    hh: float,
    fob_unit: float,
    freight_unit: float,
    freight: dict[str, Any],
    waha_basis: float | None,
    brent: float | None,
) -> tuple[float | None, str]:
    des = fob_unit + freight_unit
    regas = freight["values"]["regas_usd_mmbtu"]
    if root == "MNG":
        return hh, "1/10 contract size; same Henry Hub marginal clearing per MMBtu"
    if root == "NG":
        return None, (
            "CONUS dry-gas marginal-cost stack PIT_MISSING: EIA DPR publishes no basin breakeven-cost "
            "or completion series, so the power/storage balance cannot be converted to a cost curve; "
            "the HH strip is a market input to FOB, not a bottom-up fundamental"
        )
    if root in {"LNG", "GPF"}:
        return fob_unit, "feedgas multiplier * HH + tolling"
    if root == "TFM":
        return (des + regas) * 3.41214 / freight["values"]["fx_eur_usd"], "(USGC FOB + freight + regas) * 3.41214 / FX"
    if root == "TTE":
        return des + regas, "USGC FOB + freight + regas"
    if root == "M":
        return (des + regas) * 0.10 / freight["values"]["fx_gbp_usd"], "USD/MMBtu to GBP/therm"
    if root == "JKM":
        return des, "USGC FOB + Panama freight + BOG loss"
    if root == "WAH":
        return None, (
            "Permian associated-gas netback PIT_MISSING: pipe_tariff_usd_mmbtu and an observed "
            "associated-gas ratio are unavailable from the free EIA, Enbridge LINK and Energy Transfer "
            "EBB endpoints; the market Waha basis is not a bottom-up fundamental"
        )
    if root == "B":
        return None, (
            "Brent fundamental PIT_MISSING: no free observed oil-indexed LNG slope or crude-quality and "
            "freight-netback series; the 11.5%-14.5% slope is a market convention, and market Brent is "
            "not a bottom-up fundamental"
        )
    return None, "unsupported root"


def value_all(conn: Any, as_of_utc: str, persist: bool = True) -> list[dict[str, Any]]:
    freight = build_freight(conn, as_of_utc)
    rows: list[dict[str, Any]] = []
    calc_timestamp = _utc_now()
    for root, contract in CONTRACTS.items():
        season_rows: dict[str, dict[str, Any]] = {}
        for season_month, fallback_month in SEASONS:
            missing = list(freight["missing"])
            hh_obs = _pick(conn, "hh_forward_usd_mmbtu", as_of_utc, entity="NG", period=season_month, fallback_period=fallback_month)
            hh = _need(hh_obs, "hh_forward_usd_mmbtu", missing)
            market_obs = _market(conn, contract, season_month, fallback_month, as_of_utc)
            market = _need(market_obs, contract.market_metric, missing)
            waha_obs = _pick(conn, "waha_basis_usd_mmbtu", as_of_utc, entity="WAH", period=season_month, fallback_period=fallback_month)
            brent_obs = _pick(conn, "brent_forward_usd_bbl", as_of_utc, entity="B", period=season_month, fallback_period=fallback_month)
            waha = float(waha_obs["value_numeric"]) if waha_obs and waha_obs.get("value_numeric") is not None else None
            brent = float(brent_obs["value_numeric"]) if brent_obs and brent_obs.get("value_numeric") is not None else None
            fob_unit = _fob_unit(hh, freight)
            freight_unit = _freight_unit(freight, fob_unit)
            fundamental, basis = _fundamental(root, hh, fob_unit, freight_unit, freight, waha, brent)
            market_usd = _quote_to_usd(root, market, contract.unit, freight)
            fundamental_usd = (
                _quote_to_usd(root, fundamental, contract.unit, freight) if fundamental is not None else None
            )
            alpha = (
                market_usd - fundamental_usd
                if market_usd is not None and fundamental_usd is not None
                else None
            )
            fundamental_missing = None if fundamental is not None else basis
            sensitivity = 0.0
            if root in {"TFM", "TTE", "M", "JKM"}:
                # Alpha and freight are both in USD/MMBtu after quote conversion.
                sensitivity = 0.10 * freight_unit
            row = {
                "contract_root": root,
                "contract_name": contract.name,
                "contract_month": season_month,
                "fallback_month": fallback_month,
                "calc_timestamp": calc_timestamp,
                "fundamental_price": fundamental,
                "market_settle_price": market,
                "basis_spread": (fundamental - market) if fundamental is not None and market is not None else None,
                "unit": contract.unit,
                "as_of_utc": as_of_utc,
                "regime": "INSUFFICIENT_PIT",
                "alpha_spread_mmbtu": alpha,
                "sensitivity_10pct_freight": sensitivity,
                "missing_inputs": sorted(
                    set(missing) | ({fundamental_missing} if fundamental_missing else set())
                ),
                "fundamental_missing": fundamental_missing,
                "solver_version": SOLVER_VERSION,
                "lineage": {
                    "model_basis": basis,
                    "fundamental_missing": fundamental_missing,
                    "formula_fob": "feedgas_multiplier * HH + tolling_usd_mmbtu",
                    "formula_des": "fob_usgc_unit + total_freight_usd / delivered_mmbtu",
                    "formula_alpha": "market_usd_mmbtu - fundamental_usd_mmbtu",
                    "cargo": {
                        "vol_m3": freight["vol_m3"],
                        "cargo_mmbtu": freight["cargo_mmbtu"],
                        "feedgas_mmbtu": freight["feedgas_mmbtu"],
                        "delivered_mmbtu": freight["delivered_mmbtu"],
                        "bog_lost_mmbtu": freight["bog_lost_mmbtu"],
                        "bog_loss_pct": freight["bog_lost_mmbtu"] / freight["cargo_mmbtu"],
                        "charter_cost_total": freight["charter_cost_total"],
                        "bunker_cost_total": freight["bunker_cost_total"],
                        "bunker_burn_mt_day": freight["values"]["bunker_burn_mt_day"],
                        "canal_fee_roundtrip_usd": freight["values"]["canal_fee_roundtrip_usd"],
                        "port_charges_roundtrip_usd": freight["values"]["port_charges_roundtrip_usd"],
                        "fixed_freight_usd": freight["fixed_freight"],
                        "bog_opportunity_cost": freight["bog_lost_mmbtu"] * fob_unit,
                        "total_freight_usd": freight["fixed_freight"] + freight["bog_lost_mmbtu"] * fob_unit,
                        "freight_unit": freight_unit,
                        "fob_usgc_unit": fob_unit,
                        "des_japan_unit": fob_unit + freight_unit,
                        "voyage_days_laden": freight["values"]["voyage_days_laden"],
                        "bog_rate_per_day": freight["values"]["bog_rate_per_day"],
                        "charter_rate_usd_day": freight["values"]["charter_rate_usd_day"],
                        "bunker_vlsfo_usd_mt": freight["values"]["bunker_vlsfo_usd_mt"],
                        "regas_usd_mmbtu": freight["values"]["regas_usd_mmbtu"],
                    },
                    "market": _lineage(market_obs),
                    "hh": _lineage(hh_obs),
                    "inputs": {k: v for k, v in freight["lineage"].items() if v},
                    "pit_filter": "available_at <= as_of_utc",
                    "season_month": season_month,
                },
            }
            season_rows[season_month] = row
            rows.append(row)
        # The curve regime is a market-structure fact (Section 2): US domestic
        # contango versus global backwardation. Using fundamentals here would
        # relabel a market shape with a cost signal and is not a curve regime.
        summer = season_rows["2027-SUM"]["market_settle_price"]
        winter = season_rows["2028-WIN"]["market_settle_price"]
        regime = _regime(root, summer, winter)
        for row in season_rows.values():
            row["regime"] = regime
            row["cost_regime"] = _cost_regime(
                row["market_settle_price"], row["fundamental_price"]
            )
            row["lineage"]["cost_regime"] = row["cost_regime"]
    if persist:
        for row in rows:
            store.insert_valuation(conn, row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile ten LNG forward contracts from PIT observations")
    parser.add_argument("--as-of", default=REFERENCE_AS_OF)
    parser.add_argument("--db", default=str(store.DEFAULT_DB_PATH))
    parser.add_argument("--json-out", default=str(BASE_DIR / "data" / "valuation_report.json"))
    parser.add_argument("--no-persist", action="store_true")
    args = parser.parse_args()
    conn = store.connect(args.db)
    try:
        store.migrate(conn)
        store.seed_input_registry(conn)
        store.seed_reference_anchors(conn)
        rows = value_all(conn, args.as_of, persist=not args.no_persist)
    finally:
        conn.close()
    Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json_out).write_text(json.dumps(rows, indent=2, sort_keys=True), encoding="utf-8")
    print(
        f"{'ROOT':5} {'MONTH':9} {'FUND':>10} {'MKT':>10} {'BASIS':>10} "
        f"{'ALPHA$':>10} {'REGIME':13} {'MISSING':>3}"
    )
    for row in rows:
        def fmt(value: float | None) -> str:
            return "PIT_MISSING" if value is None else f"{value:.6f}"
        print(
            f"{row['contract_root']:5} {row['contract_month']:9} {fmt(row['fundamental_price']):>10} "
            f"{fmt(row['market_settle_price']):>10} {fmt(row['basis_spread']):>10} "
            f"{fmt(row['alpha_spread_mmbtu']):>10} {row['regime']:13} {len(row['missing_inputs']):>3}"
        )
    cargo = rows[0]["lineage"]["cargo"]
    print(
        json.dumps(
            {
                "cargo_mmbtu": cargo["cargo_mmbtu"],
                "feedgas_mmbtu": cargo["feedgas_mmbtu"],
                "delivered_mmbtu": round(cargo["delivered_mmbtu"], 2),
                "bog_lost_mmbtu": round(cargo["bog_lost_mmbtu"], 2),
                "freight_unit": round(cargo["freight_unit"], 6),
                "des_japan_unit": round(cargo["des_japan_unit"], 6),
                "valuations": len(rows),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
