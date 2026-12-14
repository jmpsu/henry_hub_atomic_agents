import os, re
from datetime import datetime, timezone
import httpx
from bs4 import BeautifulSoup
import ingest

UA = "Mozilla/5.0 (compatible; HenryHubPIT/1.0)"
def collect(conn):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tgt = now[:10] + "T00:00:00Z"
    out = []
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True) as client:
        r = client.get(os.environ["NG_WEEKLY_URL"], timeout=20)
        h = ingest.archive_payload(conn, r.content, "eia_ng_weekly", os.environ["NG_WEEKLY_URL"], 200, now, "text/html")
        txt = BeautifulSoup(r.text, "html.parser").get_text("\n", strip=True)
        hubs = {}
        for k, pat in [("HH", r"Henry Hub[^0-9\n]{0,40}\$?([0-9]+\.[0-9]{2})"), ("HSC", r"Houston Ship Channel[^0-9\n]{0,60}\$?([0-9]+\.[0-9]{2})"), ("TZ6", r"Transco Zone 6[^0-9\n]{0,60}\$?([0-9]+\.[0-9]{2})"), ("Waha", r"Waha[^0-9\n]{0,60}\$?([0-9]+\.[0-9]{2})")]:
            ms = re.findall(pat, txt, flags=re.I)
            if ms:
                hubs[k] = float(ms[-1])
        hh = hubs.get("HH")
        writes = []
        if "Waha" in hubs:
            writes.append(("Agent_Gas_Waha_Spot", hubs["Waha"], "Permian"))
            if hh is not None:
                writes.append(("Agent_NATGAS_Waha_Basis", round(hubs["Waha"] - hh, 4), "Permian"))
        if "HSC" in hubs and hh is not None:
            writes.append(("Agent_Houston_ShipChannel_Basis", round(hubs["HSC"] - hh, 4), "HSC"))
        if "TZ6" in hubs and hh is not None:
            writes.append(("Agent_NATGAS_TranscoZone6_Basis", round(hubs["TZ6"] - hh, 4), "TZ6"))
        for aid, val, scope in writes:
            added = 1 if ingest.record_observation(conn, agent_id=aid, target_timestamp=tgt, available_timestamp=now, published_timestamp=now, value=val, source_id="eia_ng_weekly", source_url=os.environ["NG_WEEKLY_URL"], unit="USD/MMBtu", geographic_scope=scope, raw_payload_hash=h, quality_status="validated", provenance="measured") else 0
            out.append({"agent": aid, "value": val, "observations_new": added})
    return out
