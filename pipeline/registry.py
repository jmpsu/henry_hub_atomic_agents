from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InputSpec:
    input_id: str
    name: str
    target_contracts: tuple[str, ...]
    source_name: str
    source_url: str
    required_fields: tuple[str, ...]


@dataclass(frozen=True)
class MetricSpec:
    metric_name: str
    unit: str
    cadence: str
    description: str


INPUTS: tuple[InputSpec, ...] = (
    InputSpec("INP-01", "NYMEX/ICE contract specifications and final settlement rules", ("NG", "MNG", "LNG", "GPF", "TFM", "TTE", "M", "JKM", "WAH", "B"), "CME Group and ICE Futures Europe", "https://www.cmegroup.com/markets/energy/natural-gas.html", ("contract_size", "tick_size", "settlement_rule", "last_trade_date", "delivery_point")),
    InputSpec("INP-02", "Global LNG carrier fleet", ("LNG", "GPF", "JKM"), "GIIGNL annual report", "https://www.giignl.org/", ("vessel_count", "orderbook_count", "cargo_capacity_m3", "propulsion_type")),
    InputSpec("INP-03", "LNG custody transfer and cargo composition", ("LNG", "GPF", "JKM"), "GIIGNL custody transfer handbook", "https://www.giignl.org/publications", ("mmbtu_per_m3", "density", "gross_heating_value", "tank_loading_limit")),
    InputSpec("INP-04", "US natural gas production", ("NG", "MNG", "WAH", "LNG", "GPF"), "EIA bulk NG", "https://api.eia.gov/bulk/NG.zip", ("dry_gas_production_bcfd", "state_production", "monthly_period")),
    InputSpec("INP-05", "Major US shale basin upstream economics", ("NG", "MNG", "WAH"), "EIA Drilling Productivity Report", "https://www.eia.gov/petroleum/drilling/xls/dpr-data.xlsx", ("rig_count", "completion_count", "basin_production", "breakeven_cost")),
    InputSpec("INP-06", "Associated gas and crude-to-gas ratios", ("NG", "MNG", "WAH", "B"), "EIA PET bulk and FRED", "https://api.eia.gov/bulk/PET.zip", ("wti_spot", "associated_gas_ratio", "gas_oil_ratio")),
    InputSpec("INP-07", "NGL and ethane rejection economics", ("NG", "MNG", "WAH", "B"), "EIA PET bulk", "https://api.eia.gov/bulk/PET.zip", ("mont_belvieu_price", "ethane_rejection_bcfd", "ngl_fractionation")),
    InputSpec("INP-08", "US natural gas power burn", ("NG", "MNG", "WAH"), "EIA bulk NG", "https://api.eia.gov/bulk/NG.zip", ("power_burn_bcfd", "electricity_generation", "cooling_demand")),
    InputSpec("INP-09", "NOAA/CPC heating and cooling degree days", ("NG", "MNG", "TFM", "TTE", "M"), "NOAA Climate Prediction Center", "https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/", ("hdd", "cdd", "population_weight", "forecast_period")),
    InputSpec("INP-10", "US natural gas demand", ("NG", "MNG", "WAH"), "EIA bulk NG", "https://api.eia.gov/bulk/NG.zip", ("residential_commercial_bcfd", "industrial_bcfd", "total_consumption_bcfd")),
    InputSpec("INP-11", "Cross-border and inter-basin pipeline flows", ("NG", "MNG", "WAH", "TFM", "TTE", "M"), "ENTSOG, CER and CENAGAS", "https://transparency.entsog.eu/api/v1/operationaldatas", ("pipeline_flow_mmcfd", "point", "direction", "interconnector")),
    InputSpec("INP-12", "US LNG feedgas demand and terminal capacity", ("NG", "MNG", "LNG", "GPF", "JKM"), "EIA bulk NG and DOE FECM", "https://api.eia.gov/bulk/NG.zip", ("lng_exports_mmcf", "feedgas_bcfd", "terminal_capacity_mtpa", "utilization")),
    InputSpec("INP-13", "Global LNG storage and regasification inventories", ("LNG", "GPF", "JKM", "TFM", "TTE", "M"), "GIE AGSI and ENTSOG", "https://agsi.gie.eu/api", ("storage_pct_full", "storage_twh", "regas_capacity", "sendout")),
    InputSpec("INP-14", "Forward curves and market settles", ("NG", "MNG", "LNG", "GPF", "TFM", "TTE", "M", "JKM", "WAH", "B"), "CME Group and ICE public market data", "https://www.cmegroup.com/markets/energy/natural-gas/natural-gas.settlements.html", ("settle_price", "contract_month", "volume", "open_interest", "fx_rate")),
    InputSpec("INP-15", "SPA fuel-gas and Brent linkage", ("LNG", "GPF", "JKM", "B"), "SEC EDGAR Cheniere filings", "https://data.sec.gov/api/xbrl/companyfacts/CIK0000003570.json", ("fuel_gas_pct", "brent_slope", "price_formula")),
    InputSpec("INP-16", "Liquefaction tolling fees", ("LNG", "GPF", "JKM"), "SEC EDGAR Cheniere filings", "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000003570", ("tolling_fee", "capacity_charge", "contract_term")),
    InputSpec("INP-17", "Voyage distances, canal transits and shipping routes", ("LNG", "GPF", "JKM", "WAH"), "NGA Pub 151 and port authorities", "https://msi.nga.mil/Publications/NGAPublications", ("distance_nm", "laden_days", "ballast_days", "canal_required")),
    InputSpec("INP-18", "Charter rates and vessel availability", ("LNG", "GPF", "JKM"), "Hellenic Shipping News and Fearnleys", "https://www.hellenicshippingnews.com/category/lng-shipping/", ("charter_rate_usd_day", "vessel_availability", "spot_fixture")),
    InputSpec("INP-19", "Boil-off gas rates", ("LNG", "GPF", "JKM"), "GTT membrane system data", "https://www.gtt.fr/", ("bog_rate_per_day", "membrane_type", "guarantee")),
    InputSpec("INP-20", "Bunker fuel prices", ("LNG", "GPF", "JKM"), "Ship and Bunker", "https://shipandbunker.com/prices", ("vlsfo_usd_mt", "mgo_usd_mt", "port")),
    InputSpec("INP-21", "Panama Canal tariffs and congestion", ("LNG", "GPF", "JKM"), "Panama Canal Authority", "https://www.pancanal.com/en/maritime-services/tariffs/", ("canal_toll_usd", "transit_slots", "wait_days", "draft_limit")),
    InputSpec("INP-22", "Port dues and terminal handling", ("LNG", "GPF", "JKM"), "Sabine Pilots and destination ports", "https://www.sabinepilots.com/", ("port_dues_usd", "pilotage_usd", "terminal_handling_usd")),
)


METRICS: dict[str, MetricSpec] = {
    "hh_forward_usd_mmbtu": MetricSpec("hh_forward_usd_mmbtu", "USD/MMBtu", "daily", "Henry Hub forward settle by contract month"),
    "mng_forward_usd_mmbtu": MetricSpec("mng_forward_usd_mmbtu", "USD/MMBtu", "daily", "Mini Henry Hub forward settle"),
    "lng_fob_usd_mmbtu": MetricSpec("lng_fob_usd_mmbtu", "USD/MMBtu", "daily", "US Gulf Coast LNG FOB forward"),
    "gpf_usd_mmbtu": MetricSpec("gpf_usd_mmbtu", "USD/MMBtu", "daily", "Gulf Coast FOB forward"),
    "ttf_forward_eur_mwh": MetricSpec("ttf_forward_eur_mwh", "EUR/MWh", "daily", "ICE Endex TTF forward"),
    "tte_forward_usd_mmbtu": MetricSpec("tte_forward_usd_mmbtu", "USD/MMBtu", "daily", "TTF USD-equivalent forward"),
    "nbp_forward_gbp_therm": MetricSpec("nbp_forward_gbp_therm", "GBP/therm", "daily", "ICE NBP forward"),
    "jkm_forward_usd_mmbtu": MetricSpec("jkm_forward_usd_mmbtu", "USD/MMBtu", "daily", "ICE JKM forward settle"),
    "waha_basis_usd_mmbtu": MetricSpec("waha_basis_usd_mmbtu", "USD/MMBtu", "daily", "Waha basis to Henry Hub"),
    "brent_forward_usd_bbl": MetricSpec("brent_forward_usd_bbl", "USD/bbl", "daily", "ICE Brent forward"),
    "tolling_usd_mmbtu": MetricSpec("tolling_usd_mmbtu", "USD/MMBtu", "annual", "Take-or-pay liquefaction fee"),
    "feedgas_multiplier": MetricSpec("feedgas_multiplier", "ratio", "annual", "Feedgas per MMBtu of LNG output"),
    "cargo_nominal_m3": MetricSpec("cargo_nominal_m3", "m3", "annual", "Reference vessel cargo capacity"),
    "cargo_max_loading_pct": MetricSpec("cargo_max_loading_pct", "ratio", "annual", "Maximum cargo tank loading"),
    "lng_mmbtu_per_m3": MetricSpec("lng_mmbtu_per_m3", "MMBtu/m3", "annual", "LNG energy density"),
    "lng_density_kg_m3": MetricSpec("lng_density_kg_m3", "kg/m3", "annual", "LNG density"),
    "lng_gcv_mj_kg": MetricSpec("lng_gcv_mj_kg", "MJ/kg", "annual", "LNG gross calorific value"),
    "voyage_days_laden": MetricSpec("voyage_days_laden", "days", "annual", "Laden voyage duration"),
    "voyage_days_ballast": MetricSpec("voyage_days_ballast", "days", "annual", "Ballast voyage duration"),
    "voyage_distance_nm": MetricSpec("voyage_distance_nm", "nm", "annual", "One-way route distance"),
    "charter_rate_usd_day": MetricSpec("charter_rate_usd_day", "USD/day", "weekly", "LNG spot charter rate"),
    "bunker_vlsfo_usd_mt": MetricSpec("bunker_vlsfo_usd_mt", "USD/MT", "daily", "VLSFO bunker price"),
    "bunker_burn_mt_day": MetricSpec("bunker_burn_mt_day", "MT/day", "annual", "Pilot fuel burn"),
    "canal_fee_roundtrip_usd": MetricSpec("canal_fee_roundtrip_usd", "USD", "annual", "Panama Canal roundtrip fee"),
    "port_charges_roundtrip_usd": MetricSpec("port_charges_roundtrip_usd", "USD", "annual", "Port and pilotage charges"),
    "bog_rate_per_day": MetricSpec("bog_rate_per_day", "ratio/day", "annual", "Boil-off gas rate"),
    "regas_usd_mmbtu": MetricSpec("regas_usd_mmbtu", "USD/MMBtu", "annual", "Regasification benchmark"),
    "fx_eur_usd": MetricSpec("fx_eur_usd", "USD/EUR", "daily", "EUR/USD exchange rate"),
    "fx_gbp_usd": MetricSpec("fx_gbp_usd", "USD/GBP", "daily", "GBP/USD exchange rate"),
    "dry_gas_production_bcfd": MetricSpec("dry_gas_production_bcfd", "Bcf/d", "monthly", "US dry natural gas production"),
    "power_burn_bcfd": MetricSpec("power_burn_bcfd", "Bcf/d", "monthly", "Natural gas consumed for electricity"),
    "industrial_demand_bcfd": MetricSpec("industrial_demand_bcfd", "Bcf/d", "monthly", "Industrial natural gas deliveries"),
    "residential_commercial_bcfd": MetricSpec("residential_commercial_bcfd", "Bcf/d", "monthly", "Residential and commercial demand"),
    "total_consumption_bcfd": MetricSpec("total_consumption_bcfd", "Bcf/d", "monthly", "Total US natural gas consumption"),
    "lng_exports_mmcf": MetricSpec("lng_exports_mmcf", "MMcf", "monthly", "US LNG gross exports"),
    "lng_feedgas_bcfd": MetricSpec("lng_feedgas_bcfd", "Bcf/d", "monthly", "US LNG terminal feedgas"),
    "storage_lower48_bcf": MetricSpec("storage_lower48_bcf", "Bcf", "weekly", "Lower 48 working gas storage"),
    "storage_net_change_bcf": MetricSpec("storage_net_change_bcf", "Bcf", "weekly", "Weekly storage change"),
    "hdd_population_weighted": MetricSpec("hdd_population_weighted", "HDD", "daily", "Population-weighted heating degree days"),
    "cdd_population_weighted": MetricSpec("cdd_population_weighted", "CDD", "daily", "Population-weighted cooling degree days"),
    "wti_spot_usd_bbl": MetricSpec("wti_spot_usd_bbl", "USD/bbl", "daily", "WTI spot crude"),
    "ngl_mont_belvieu_usd_gal": MetricSpec("ngl_mont_belvieu_usd_gal", "USD/gal", "daily", "Mont Belvieu NGL composite"),
    "rig_count": MetricSpec("rig_count", "count", "weekly", "Active gas-directed rig count"),
    "basin_gas_production_mmcfd": MetricSpec("basin_gas_production_mmcfd", "MMcf/d", "monthly", "Shale basin natural gas output"),
    "basin_gas_production_per_rig_mcfd": MetricSpec("basin_gas_production_per_rig_mcfd", "Mcf/d/rig", "monthly", "Shale basin gas productivity per active rig"),
    "pipeline_flow_mmcfd": MetricSpec("pipeline_flow_mmcfd", "MMcf/d", "daily", "Interconnector physical flow"),
    "storage_pct_full": MetricSpec("storage_pct_full", "percent", "daily", "EU aggregate storage fullness"),
    "vessel_count": MetricSpec("vessel_count", "count", "annual", "LNG carrier fleet size"),
    "orderbook_count": MetricSpec("orderbook_count", "count", "annual", "LNG carrier orderbook"),
    "canal_transit_count": MetricSpec("canal_transit_count", "count", "daily", "Neopanamax LNG transits"),
    "terminal_capacity_mtpa": MetricSpec("terminal_capacity_mtpa", "MTPA", "annual", "US LNG liquefaction capacity"),
    "feedgas_utilization_pct": MetricSpec("feedgas_utilization_pct", "percent", "monthly", "Feedgas utilization"),
}
