#!/usr/bin/env bash
# RUN_ON_LAPTOP.sh
# Optional laptop client for the LNG PIT DSS.
#
# Production runs on the VPS and is published through Cloudflare:
#   https://markets.joeysvault.app
#
# This script never installs a production service, starts a collector, edits
# cloudflared, or makes the laptop an origin. Use it to verify the live system
# from a laptop, inspect status, or create a local development checkout.
#
# Usage:
#   bash RUN_ON_LAPTOP.sh              # verify the public production system
#   bash RUN_ON_LAPTOP.sh status       # concise live status
#   bash RUN_ON_LAPTOP.sh dev          # optional local development checkout
#
# Environment overrides:
#   COMMIT=... BRANCH=... REPO_DIR=... PUBLIC_URL=...

set -Eeuo pipefail

COMMIT="${COMMIT:-}"
BRANCH="${BRANCH:-quant-hub-build}"
ORIGIN="${ORIGIN:-https://github.com/jmpsu/henry_hub_atomic_agents.git}"
REPO_DIR="${REPO_DIR:-$HOME/Projects/henry_hub_atomic_agents}"
PUBLIC_URL="${PUBLIC_URL:-https://markets.joeysvault.app}"
MODE="${1:-${MODE:-verify}}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

log()  { printf '\n[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
fail() { printf '\n[FAIL] %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || fail "missing required command: $1"; }

need curl
need python3

fetch_json() {
  local url="$1" out="$2"
  curl -fsS --max-time 45 -H 'User-Agent: lng-dss-laptop-client/2.0' "$url" -o "$out" \
    || fail "cannot fetch $url"
}

gate_payload() {
  python3 - "$1" <<'PY'
import json, re, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
contracts = p.get("contracts") or []
roots = {c.get("contract_root") for c in contracts}
expected = {"NG", "MNG", "LNG", "GPF", "TFM", "TTE", "M", "JKM", "WAH", "B"}
assert len(contracts) == 20, f"expected 20 contract rows, got {len(contracts)}"
assert roots == expected, f"roots mismatch: {sorted(roots)}"
assert re.fullmatch(r"run_[0-9a-f]{32}", p.get("run_id") or ""), p.get("run_id")
assert p.get("as_of_utc"), "missing as_of_utc"
assert len(p.get("modules") or []) == 8, "expected 8 modules"
assert len(p.get("inputs") or []) == 22, "expected 22 inputs"
assert (p.get("telemetry") or {}).get("items_total") == 49, "expected 49 telemetry items"
assert len(p.get("archetypes") or []) == 5, "expected 5 tooltip archetypes"
assert p.get("solver_version") == "lng-bottom-up-1.0.0", p.get("solver_version")
priced = [c for c in contracts if c.get("fundamental_price") is not None]
missing = [c for c in contracts if c.get("fundamental_price") is None]
assert len(priced) >= 14, f"only {len(priced)} priced rows"
assert all(c.get("missing_inputs") for c in missing), "missing row without a reason"
assert all((c.get("lineage") or {}).get("model_basis") for c in priced), "priced row without a basis"
priced_roots = {c.get("contract_root") for c in priced}
print(
    f"PAYLOAD_PASS run_id={p['run_id']} as_of={p['as_of_utc']} "
    f"rows={len(contracts)} roots={len(roots)} priced={len(priced)} "
    f"pit_missing={len(missing)} modules={len(p['modules'])} "
    f"inputs={len(p['inputs'])} telemetry={p['telemetry']['items_total']}"
)
print(
    f"SECTION9_GATE2 roots_priced={len(priced_roots)}/10 "
    f"status={'PASS' if len(priced_roots) == 10 else 'PARTIAL'} "
    f"pit_missing_roots={','.join(sorted(roots - priced_roots))}"
)
PY
}

gate_html() {
  python3 - "$1" <<'PY'
import sys
text = open(sys.argv[1], encoding="utf-8").read()
assert text.count("data-module=") == 8, "expected 8 module mount points"
for archetype in "ABCDE":
    assert f'data-archetype="{archetype}"' in text, f"missing archetype {archetype}"
for marker in ("provenance-drawer", "hallucination-barometer", "refresh"):
    assert marker in text, f"missing UI marker {marker}"
print("HTML_PASS modules=8 archetypes=5 provenance=1")
PY
}

gate_health() {
  python3 - "$1" <<'PY'
import json, sys
h = json.load(open(sys.argv[1], encoding="utf-8"))
gov = h.get("cost_governor") or {}
assert h.get("status") in {"ok", "healthy"}, h.get("status")
assert gov.get("within_target") is True, gov
assert gov.get("within_hard_cap") is True, gov
assert float(gov.get("cap_usd", 0)) <= 5.0, gov
print(
    f"HEALTH_PASS valuations={h.get('valuations')} chunks={h.get('knowledge_chunks')} "
    f"spend_usd={gov.get('spend_usd')} cap_usd={gov.get('cap_usd')}"
)
PY
}

case "$MODE" in
  verify)
    log "Verifying production at $PUBLIC_URL (no laptop service is started)"
    fetch_json "$PUBLIC_URL/api/v1/alpha-visuals/latest" "$TMP_DIR/payload.json"
    gate_payload "$TMP_DIR/payload.json"
    curl -fsS --max-time 45 -H 'User-Agent: lng-dss-laptop-client/2.0' \
      "$PUBLIC_URL/" -o "$TMP_DIR/index.html" || fail "cannot fetch public HTML"
    gate_html "$TMP_DIR/index.html"
    fetch_json "$PUBLIC_URL/healthz" "$TMP_DIR/health.json"
    gate_health "$TMP_DIR/health.json"
    log "Public production verification passed"
    ;;

  status)
    log "Live status at $PUBLIC_URL"
    fetch_json "$PUBLIC_URL/healthz" "$TMP_DIR/health.json"
    gate_health "$TMP_DIR/health.json"
    fetch_json "$PUBLIC_URL/api/v1/alpha-visuals/latest" "$TMP_DIR/payload.json"
    python3 - "$TMP_DIR/payload.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"run_id={p['run_id']} as_of={p['as_of_utc']} generated={p.get('generated_at_utc')}")
print("modules=" + ",".join(f"{m['module_id']}:{m['status']}" for m in p["modules"]))
print("contract_rows=%d roots=%d" % (len(p["contracts"]), len({c["contract_root"] for c in p["contracts"]})))
PY
    ;;

  dev)
    log "Creating an optional development checkout at $REPO_DIR"
    need git
    if [ ! -d "$REPO_DIR/.git" ]; then
      [ ! -e "$REPO_DIR" ] || fail "$REPO_DIR exists and is not a git checkout"
      git clone --branch "$BRANCH" "$ORIGIN" "$REPO_DIR"
    fi
    git -C "$REPO_DIR" fetch origin "$BRANCH"
    if [ -z "$COMMIT" ]; then
      COMMIT="$(git -C "$REPO_DIR" rev-parse "origin/$BRANCH")"
    fi
    git -C "$REPO_DIR" cat-file -e "${COMMIT}^{commit}" \
      || fail "commit $COMMIT is not present after fetch"
    if [ -n "$(git -C "$REPO_DIR" status --porcelain --untracked-files=no)" ]; then
      fail "$REPO_DIR has tracked local changes; commit or stash them first"
    fi
    git -C "$REPO_DIR" checkout --detach "$COMMIT"
    if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
      python3 -m venv "$REPO_DIR/.venv"
    fi
    "$REPO_DIR/.venv/bin/python" -m pip install --disable-pip-version-check \
      --upgrade pip >/dev/null
    "$REPO_DIR/.venv/bin/python" -m pip install --disable-pip-version-check \
      -r "$REPO_DIR/requirements.txt"
    log "Development checkout ready at $REPO_DIR (commit $COMMIT)"
    log "Run locally only: cd $REPO_DIR && .venv/bin/uvicorn service.lng_dss:app --host 127.0.0.1 --port 8098"
    log "The laptop is not the production origin; production remains https://markets.joeysvault.app"
    ;;

  *)
    fail "unknown mode: $MODE (use verify, status, or dev)"
    ;;
esac
