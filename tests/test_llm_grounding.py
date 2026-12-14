from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import llm  # noqa: E402


def _output(driver: str, impact: str = "Observed physical constraint.") -> dict[str, str]:
    return {
        "regime_status": "PHYSICAL_CONSTRAINT",
        "causal_driver": driver,
        "quantified_impact": impact,
    }


def test_grounding_accepts_ratio_to_percent_and_rounding():
    context = '{"cargo_max_loading":0.985,"freight_unit":1.6268803280207838}'
    citations = [{"excerpt": "cargo max loading 98.5%; freight 1.627 per MMBtu"}]
    result = llm._grounding(
        _output("Loading 98.5%; freight 1.627 and 1.63 per MMBtu."),
        context,
        citations,
    )
    assert result["numeric_claims"] == [98.5, 1.627, 1.63]
    assert result["unsupported_numeric_count"] == 0
    assert result["numeric_coverage"] == 1.0
    assert result["citation_coverage"] == 1.0
    assert result["citation_count"] == 1


def test_grounding_accepts_rounded_integer_claim_from_precise_citation():
    context = '{"total_freight_usd":6163569.813424127,"bog_lost_mmbtu":81403.82387734065}'
    citations = [{"excerpt": "total freight 6163569.813424127 USD; BOG lost 81403.82387734065 MMBtu"}]
    result = llm._grounding(
        _output("Freight 6163570 USD and BOG 81404 MMBtu."),
        context,
        citations,
    )
    assert result["numeric_claims"] == [6163570.0, 81404.0]
    assert result["unsupported_numeric_count"] == 0
    assert result["citation_coverage"] == 1.0


def test_grounding_keeps_arithmetic_hallucination_unsupported():
    context = '{"fob_usgc_unit":5.6993,"regas_usd_mmbtu":0.25}'
    result = llm._grounding(_output("Netback 5.449 per MMBtu."), context)
    assert result["numeric_claims"] == [5.449]
    assert result["unsupported_numeric_count"] == 1
    assert result["numeric_coverage"] == 0.0


def test_grounding_scores_numbers_even_when_fallback_phrase_is_present():
    context = '{"rig_count":317,"production_bcfd":109.54}'
    result = llm._grounding(
        _output("Insufficient physical telemetry", "Rigs 317 and production 109.54 Bcf/d."),
        context,
    )
    assert result["numeric_claims"] == [317, 109.54]
    assert result["unsupported_numeric_count"] == 0
    assert result["numeric_coverage"] == 1.0


def test_grounding_ignores_digits_embedded_in_identifiers():
    context = '{"storage_lower48_bcf":3811.0,"telemetry_unavailable":39}'
    result = llm._grounding(
        _output("storage_lower48_bcf 3811.0; T47 unavailable 39."),
        context,
    )
    assert result["numeric_claims"] == [3811.0, 39.0]
    assert result["unsupported_numeric_count"] == 0


def test_citation_coverage_is_not_numeric_coverage():
    context = '{"feedgas_multiplier":1.15}'
    citations = [{"excerpt": "A contract clause with no numeric value."}]
    result = llm._grounding(_output("Multiplier 1.15."), context, citations)
    assert result["numeric_coverage"] == 1.0
    assert result["citation_coverage"] == 0.0
