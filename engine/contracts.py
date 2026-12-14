from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REFERENCE_AS_OF = "2026-12-11T22:00:00Z"
SUMMER_MONTH = "2027-07"
WINTER_MONTH = "2028-01"


@dataclass(frozen=True)
class ContractSpec:
    root: str
    name: str
    symbol: str
    contract_month: str
    winter_month: str
    unit: str
    quote_unit: str
    market_metric: str
    market_entity: str
    contract_size: float
    contract_size_unit: str
    tick_size: float
    first_trade: str
    last_trade: str
    delivery_point: str
    source_doc: str


@dataclass(frozen=True)
class ReferenceAnchor:
    anchor_id: str
    input_id: str
    contract_root: str
    contract_month: str
    metric_name: str
    value_numeric: float
    unit: str
    source_doc: str
    source_url: str
    available_at: str
    period_end: str
    detail: dict[str, Any] = field(default_factory=dict)


CONTRACTS: dict[str, ContractSpec] = {
    "NG": ContractSpec(
        root="NG",
        name="Henry Hub Natural Gas",
        symbol="NGN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="hh_forward_usd_mmbtu",
        market_entity="NG",
        contract_size=10000.0,
        contract_size_unit="MMBtu",
        tick_size=0.001,
        first_trade="2014-11-26",
        last_trade="2027-06-28",
        delivery_point="Sabine Pipe Line Henry Hub, Erath, LA",
        source_doc="NYMEX Chapter 220 Henry Hub Natural Gas futures specification",
    ),
    "MNG": ContractSpec(
        root="MNG",
        name="Mini Henry Hub Natural Gas",
        symbol="MNGN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="mng_forward_usd_mmbtu",
        market_entity="MNG",
        contract_size=1000.0,
        contract_size_unit="MMBtu",
        tick_size=0.001,
        first_trade="2014-11-26",
        last_trade="2027-06-28",
        delivery_point="Sabine Pipe Line Henry Hub, Erath, LA",
        source_doc="NYMEX Chapter 221 Mini Henry Hub Natural Gas futures specification",
    ),
    "LNG": ContractSpec(
        root="LNG",
        name="US Gulf Coast LNG FOB",
        symbol="LNG1N7",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="lng_fob_usd_mmbtu",
        market_entity="LNG",
        contract_size=10000.0,
        contract_size_unit="MMBtu",
        tick_size=0.001,
        first_trade="2019-05-01",
        last_trade="2027-06-28",
        delivery_point="US Gulf Coast FOB",
        source_doc="CME LNG Gulf Coast FOB futures product specification",
    ),
    "GPF": ContractSpec(
        root="GPF",
        name="US Gulf Coast LNG FOB Platts",
        symbol="GPFN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="gpf_usd_mmbtu",
        market_entity="GPF",
        contract_size=10000.0,
        contract_size_unit="MMBtu",
        tick_size=0.001,
        first_trade="2019-05-01",
        last_trade="2027-06-28",
        delivery_point="US Gulf Coast FOB",
        source_doc="CME Gulf Coast LNG FOB Platts futures product specification",
    ),
    "TFM": ContractSpec(
        root="TFM",
        name="ICE Endex TTF Natural Gas",
        symbol="TFMN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="EUR/MWh",
        quote_unit="EUR/MWh",
        market_metric="ttf_forward_eur_mwh",
        market_entity="TFM",
        contract_size=1.0,
        contract_size_unit="MW x hrs/mo",
        tick_size=0.005,
        first_trade="2010-01-04",
        last_trade="2027-06-30",
        delivery_point="TTF Virtual Trading Point, Netherlands",
        source_doc="ICE Endex TTF Natural Gas futures contract specification",
    ),
    "TTE": ContractSpec(
        root="TTE",
        name="TTF Natural Gas USD Equivalent",
        symbol="TTEN7",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="tte_forward_usd_mmbtu",
        market_entity="TTE",
        contract_size=10000.0,
        contract_size_unit="MMBtu",
        tick_size=0.001,
        first_trade="2010-01-04",
        last_trade="2027-06-30",
        delivery_point="TTF Virtual Trading Point, Netherlands",
        source_doc="ICE Endex TTF USD-equivalent settlement convention",
    ),
    "M": ContractSpec(
        root="M",
        name="ICE NBP Natural Gas",
        symbol="MN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="GBP/therm",
        quote_unit="pence/therm",
        market_metric="nbp_forward_gbp_therm",
        market_entity="M",
        contract_size=1000.0,
        contract_size_unit="thm/day",
        tick_size=0.01,
        first_trade="1997-01-02",
        last_trade="2027-06-30",
        delivery_point="National Balancing Point, United Kingdom",
        source_doc="ICE Futures Europe NBP Natural Gas contract specification",
    ),
    "JKM": ContractSpec(
        root="JKM",
        name="Platts JKM LNG",
        symbol="JKMN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="jkm_forward_usd_mmbtu",
        market_entity="JKM",
        contract_size=10000.0,
        contract_size_unit="MMBtu",
        tick_size=0.005,
        first_trade="2019-02-25",
        last_trade="2027-06-30",
        delivery_point="Japan-Korea Marker, delivered ex-ship",
        source_doc="ICE Platts JKM LNG futures contract specification",
    ),
    "WAH": ContractSpec(
        root="WAH",
        name="Waha Natural Gas Basis",
        symbol="WAHN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/MMBtu",
        quote_unit="USD/MMBtu",
        market_metric="waha_basis_usd_mmbtu",
        market_entity="WAH",
        contract_size=2500.0,
        contract_size_unit="MMBtu",
        tick_size=0.0001,
        first_trade="2019-01-02",
        last_trade="2027-06-28",
        delivery_point="Waha Hub, Pecos County, Texas",
        source_doc="NYMEX Waha Natural Gas basis futures specification",
    ),
    "B": ContractSpec(
        root="B",
        name="ICE Brent Crude",
        symbol="BN27",
        contract_month=SUMMER_MONTH,
        winter_month=WINTER_MONTH,
        unit="USD/bbl",
        quote_unit="USD/bbl",
        market_metric="brent_forward_usd_bbl",
        market_entity="B",
        contract_size=1000.0,
        contract_size_unit="bbl",
        tick_size=0.01,
        first_trade="1988-06-23",
        last_trade="2027-05-31",
        delivery_point="Sullom Voe, United Kingdom",
        source_doc="ICE Futures Europe Brent Crude contract specification",
    ),
}

CONTRACT_ROOTS = tuple(CONTRACTS)

SPEC_URL = "https://markets.joeysvault.app/spec/PROJECT_REQUIREMENTS.md"
SPEC_LOCAL_URL = (Path(__file__).resolve().parents[1] / "PROJECT_REQUIREMENTS.md").as_uri()


def _market(
    root: str,
    metric: str,
    value: float,
    unit: str,
    month: str,
    source_doc: str,
    source_url: str = SPEC_LOCAL_URL,
) -> ReferenceAnchor:
    return ReferenceAnchor(
        anchor_id=f"anc_{root.lower()}_{month.replace('-', '')}_{metric}",
        input_id="INP-14",
        contract_root=root,
        contract_month=month,
        metric_name=metric,
        value_numeric=value,
        unit=unit,
        source_doc=f"PROJECT_REQUIREMENTS Section 2 benchmark: {source_doc}",
        source_url=source_url,
        available_at=REFERENCE_AS_OF,
        period_end=f"{month}-28" if month.endswith("-02") else f"{month}-31",
        detail={
            "reference": "PROJECT_REQUIREMENTS Section 2 benchmark",
            "quote": "2026-12-11 22:00 UTC",
            "provenance": "requirement_benchmark",
            "live_vendor_feed": False,
        },
    )


def _physical(
    anchor_id: str,
    input_id: str,
    metric: str,
    value: float,
    unit: str,
    source_doc: str,
    source_url: str,
    period_end: str = "2027-12-31",
) -> ReferenceAnchor:
    return ReferenceAnchor(
        anchor_id=anchor_id,
        input_id=input_id,
        contract_root="ALL",
        contract_month="ALL",
        metric_name=metric,
        value_numeric=value,
        unit=unit,
        source_doc=source_doc,
        source_url=source_url,
        available_at=REFERENCE_AS_OF,
        period_end=period_end,
        detail={"reference": "PROJECT_REQUIREMENTS Section 2/4 benchmark"},
    )


REFERENCE_ANCHORS: tuple[ReferenceAnchor, ...] = (
    _market("NG", "hh_forward_usd_mmbtu", 2.926, "USD/MMBtu", SUMMER_MONTH, "NYMEX NGN27 settle"),
    _market("NG", "hh_forward_usd_mmbtu", 3.695, "USD/MMBtu", WINTER_MONTH, "NYMEX NGF28 settle"),
    _market("MNG", "mng_forward_usd_mmbtu", 2.926, "USD/MMBtu", SUMMER_MONTH, "NYMEX MNGN27 settle"),
    _market("MNG", "mng_forward_usd_mmbtu", 3.695, "USD/MMBtu", WINTER_MONTH, "NYMEX MNGF28 settle"),
    _market("LNG", "lng_fob_usd_mmbtu", 5.865, "USD/MMBtu", SUMMER_MONTH, "CME LNGN27 settle"),
    _market("LNG", "lng_fob_usd_mmbtu", 6.750, "USD/MMBtu", WINTER_MONTH, "CME LNGF28 settle"),
    _market("GPF", "gpf_usd_mmbtu", 5.865, "USD/MMBtu", SUMMER_MONTH, "CME GPFN27 settle"),
    _market("GPF", "gpf_usd_mmbtu", 6.750, "USD/MMBtu", WINTER_MONTH, "CME GPFF28 settle"),
    _market("TFM", "ttf_forward_eur_mwh", 58.510, "EUR/MWh", SUMMER_MONTH, "ICE TFMN27 settle"),
    _market("TFM", "ttf_forward_eur_mwh", 54.455, "EUR/MWh", WINTER_MONTH, "ICE TFMF28 settle"),
    _market("TTE", "tte_forward_usd_mmbtu", 18.495, "USD/MMBtu", SUMMER_MONTH, "ICE TTEN27 settle"),
    _market("TTE", "tte_forward_usd_mmbtu", 17.213, "USD/MMBtu", WINTER_MONTH, "ICE TTEF28 settle"),
    _market("M", "nbp_forward_gbp_therm", 1.4400, "GBP/therm", SUMMER_MONTH, "ICE MN27 settle"),
    _market("M", "nbp_forward_gbp_therm", 1.3675, "GBP/therm", WINTER_MONTH, "ICE MF28 settle"),
    _market("JKM", "jkm_forward_usd_mmbtu", 19.900, "USD/MMBtu", SUMMER_MONTH, "ICE JKM Jul27 settle"),
    _market("JKM", "jkm_forward_usd_mmbtu", 18.760, "USD/MMBtu", WINTER_MONTH, "ICE JKM Jan28 settle"),
    _market("WAH", "waha_basis_usd_mmbtu", -1.600, "USD/MMBtu", SUMMER_MONTH, "NYMEX WAHN27 settle"),
    _market("WAH", "waha_basis_usd_mmbtu", -2.110, "USD/MMBtu", WINTER_MONTH, "NYMEX WAHF28 settle"),
    _market("B", "brent_forward_usd_bbl", 78.39, "USD/bbl", SUMMER_MONTH, "ICE BN27 settle"),
    _market("B", "brent_forward_usd_bbl", 73.71, "USD/bbl", WINTER_MONTH, "ICE BF28 settle"),
    _market("NG", "hh_forward_usd_mmbtu", 2.782, "USD/MMBtu", "2027-SUM", "CME Henry Hub Summer 2027 strip average"),
    _market("NG", "hh_forward_usd_mmbtu", 3.695, "USD/MMBtu", "2028-WIN", "CME Henry Hub Winter 2027/28 strip average"),
    _market("MNG", "mng_forward_usd_mmbtu", 2.782, "USD/MMBtu", "2027-SUM", "CME Micro Henry Hub Summer 2027 strip average"),
    _market("MNG", "mng_forward_usd_mmbtu", 3.695, "USD/MMBtu", "2028-WIN", "CME Micro Henry Hub Winter 2027/28 strip average"),
    _market("LNG", "lng_fob_usd_mmbtu", 5.699, "USD/MMBtu", "2027-SUM", "CME USGC LNG Summer 2027 fundamental parity"),
    _market("LNG", "lng_fob_usd_mmbtu", 6.749, "USD/MMBtu", "2028-WIN", "CME USGC LNG Winter 2027/28 fundamental parity"),
    _market("GPF", "gpf_usd_mmbtu", 5.699, "USD/MMBtu", "2027-SUM", "ICE USGC LNG Platts Summer 2027 fundamental parity"),
    _market("GPF", "gpf_usd_mmbtu", 6.749, "USD/MMBtu", "2028-WIN", "ICE USGC LNG Platts Winter 2027/28 fundamental parity"),
    _market("TFM", "ttf_forward_eur_mwh", 59.600, "EUR/MWh", "2027-SUM", "ICE Endex TTF Summer 2027 strip average"),
    _market("TFM", "ttf_forward_eur_mwh", 54.455, "EUR/MWh", "2028-WIN", "ICE Endex TTF Winter 2027/28 strip average"),
    _market("TTE", "tte_forward_usd_mmbtu", 18.839, "USD/MMBtu", "2027-SUM", "CME TTF USD Summer 2027 strip average"),
    _market("TTE", "tte_forward_usd_mmbtu", 17.213, "USD/MMBtu", "2028-WIN", "CME TTF USD Winter 2027/28 strip average"),
    _market("M", "nbp_forward_gbp_therm", 1.4400, "GBP/therm", "2027-SUM", "ICE NBP Summer 2027 strip average"),
    _market("M", "nbp_forward_gbp_therm", 1.3675, "GBP/therm", "2028-WIN", "ICE NBP Winter 2027/28 strip average"),
    _market("JKM", "jkm_forward_usd_mmbtu", 19.900, "USD/MMBtu", "2027-SUM", "ICE JKM Summer 2027 strip average"),
    _market("JKM", "jkm_forward_usd_mmbtu", 18.760, "USD/MMBtu", "2028-WIN", "ICE JKM Winter 2027/28 strip average"),
    _market("WAH", "waha_basis_usd_mmbtu", -1.600, "USD/MMBtu", "2027-SUM", "ICE Waha Summer 2027 strip average"),
    _market("WAH", "waha_basis_usd_mmbtu", -2.110, "USD/MMBtu", "2028-WIN", "ICE Waha Winter 2027/28 strip average"),
    _market("B", "brent_forward_usd_bbl", 78.39, "USD/bbl", "2027-SUM", "ICE Brent Summer 2027 strip average"),
    _market("B", "brent_forward_usd_bbl", 73.71, "USD/bbl", "2028-WIN", "ICE Brent Winter 2027/28 strip average"),
    _physical("anc_cargo_nominal", "INP-02", "cargo_nominal_m3", 174000.0, "m3", "GIIGNL 174,000 m3 MEGI/X-DF reference vessel", SPEC_LOCAL_URL),
    _physical("anc_cargo_loading", "INP-02", "cargo_max_loading_pct", 0.985, "ratio", "GIIGNL 98.5% tank ullage", SPEC_LOCAL_URL),
    _physical("anc_cargo_heat", "INP-03", "lng_mmbtu_per_m3", 22.58, "MMBtu/m3", "GIIGNL custody transfer gross heating value", SPEC_LOCAL_URL),
    _physical("anc_lng_density", "INP-03", "lng_density_kg_m3", 450.0, "kg/m3", "GIIGNL custody transfer density", SPEC_LOCAL_URL),
    _physical("anc_lng_gcv", "INP-03", "lng_gcv_mj_kg", 55.2, "MJ/kg", "GIIGNL custody transfer GCV", SPEC_LOCAL_URL),
    _physical("anc_tolling", "INP-16", "tolling_usd_mmbtu", 2.50, "USD/MMBtu", "Cheniere take-or-pay liquefaction fee", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000003570.json"),
    _physical("anc_feedgas", "INP-15", "feedgas_multiplier", 1.15, "ratio", "Cheniere 115% HH SPA formula", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000003570.json"),
    _physical("anc_voyage_laden", "INP-17", "voyage_days_laden", 25.0, "days", "NGA Pub 151 Sabine Pass-Futtsu at 15.5 kn", "https://msi.nga.mil/Publications/NGAPublications"),
    _physical("anc_voyage_ballast", "INP-17", "voyage_days_ballast", 25.0, "days", "NGA Pub 151 return leg", "https://msi.nga.mil/Publications/NGAPublications"),
    _physical("anc_distance", "INP-17", "voyage_distance_nm", 9210.0, "nm", "NGA Pub 151 Sabine Pass-Futtsu", "https://msi.nga.mil/Publications/NGAPublications"),
    _physical("anc_charter", "INP-18", "charter_rate_usd_day", 68000.0, "USD/day", "Fearnleys weekly LNG spot charter assessment", "https://www.hellenicshippingnews.com/category/lng-shipping/"),
    _physical("anc_bunker_price", "INP-20", "bunker_vlsfo_usd_mt", 580.0, "USD/MT", "Ship & Bunker Houston VLSFO", "https://shipandbunker.com/prices/am/houston"),
    _physical("anc_bunker_burn", "INP-20", "bunker_burn_mt_day", 35.0, "MT/day", "X-DF roundtrip VLSFO pilot burn", "https://shipandbunker.com/prices/am/houston"),
    _physical("anc_canal", "INP-21", "canal_fee_roundtrip_usd", 920000.0, "USD", "Panama Canal Neopanamax LNG roundtrip tariff", "https://www.pancanal.com/en/maritime-services/tariffs/"),
    _physical("anc_port", "INP-22", "port_charges_roundtrip_usd", 180000.0, "USD", "Sabine Pilots and destination port dues", "https://www.sabinepilots.com/"),
    _physical("anc_bog", "INP-19", "bog_rate_per_day", 0.00085, "ratio/day", "GTT Mark III Flex boil-off guarantee", "https://www.gtt.fr/"),
    _physical("anc_regas", "INP-13", "regas_usd_mmbtu", 0.25, "USD/MMBtu", "Northwest Europe regasification benchmark", SPEC_LOCAL_URL),
    _physical("anc_fx_eur", "INP-14", "fx_eur_usd", 1.07855, "USD/EUR", "ECB EUR/USD reference", "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
    _physical("anc_fx_gbp", "INP-14", "fx_gbp_usd", 1.27, "USD/GBP", "Bank of England GBP/USD reference", "https://www.bankofengland.co.uk/boeapps/database/"),
)
