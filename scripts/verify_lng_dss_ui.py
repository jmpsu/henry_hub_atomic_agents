#!/usr/bin/env python3
"""Headless Chrome acceptance check for the eight LNG DSS modules and five tooltip archetypes."""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from websockets.sync.client import connect


class Cdp:
    def __init__(self, ws_url):
        self.ws, self.n, self.events = connect(ws_url, max_size=64 * 1024 * 1024), 0, []

    def send(self, method, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            message = json.loads(self.ws.recv(timeout=60))
            if message.get("id") == mid:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})
            self.events.append(message)

    def js(self, expression):
        result = self.send("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if result.get("exceptionDetails"):
            raise RuntimeError(result["exceptionDetails"].get("exception", {}).get("description", "js error"))
        return result["result"].get("value")

    def drain(self, seconds=0.2):
        end = time.time() + seconds
        while time.time() < end:
            try:
                self.events.append(json.loads(self.ws.recv(timeout=0.1)))
            except TimeoutError:
                time.sleep(0.05)


def wait_js(cdp, expression, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cdp.js(expression):
            return True
        time.sleep(0.25)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8099")
    parser.add_argument("--shots", default="")
    parser.add_argument("--port", type=int, default=9341)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--max-age-minutes", type=int, default=0)
    args = parser.parse_args()

    shots = Path(args.shots) if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp()
    chrome = subprocess.Popen(
        [
            os.environ.get("CHROME_PATH", "google-chrome"),
            "--headless=new",
            "--no-sandbox",
            "--use-gl=angle",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            f"--remote-debugging-port={args.port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--hide-scrollbars",
            "--window-size=1600,1200",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    fails, notes = [], []

    def check(name, ok, detail=""):
        (notes if ok else fails).append(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

    try:
        tabs = None
        for _ in range(60):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json", timeout=1))
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        if not tabs:
            raise RuntimeError("Chrome DevTools endpoint did not start")
        cdp = Cdp(next(tab["webSocketDebuggerUrl"] for tab in tabs if tab["type"] == "page"))
        for method in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
            cdp.send(method)
        cdp.send("Emulation.setDeviceMetricsOverride", width=1600, height=1200, deviceScaleFactor=1, mobile=False)
        cdp.send("Page.navigate", url=args.base.rstrip("/") + "/")
        ready = wait_js(cdp, "!!(window.__LNG_DSS_READY__ && window.__LNG_DSS_READY__.modules)", args.timeout)
        check("page reaches ready state", ready)
        if not ready:
            raise RuntimeError("page did not become ready")
        state = cdp.js("window.__LNG_DSS_READY__")
        check("eight modules rendered", state.get("modules") == 8, json.dumps(state))
        check("five tooltip archetypes registered", state.get("archetypes") == 5, str(state.get("archetypes")))
        check("49 telemetry variables", state.get("telemetry") == 49, str(state.get("telemetry")))
        check("22 source inputs", state.get("inputs") == 22, str(state.get("inputs")))
        check("at least 600 PIT observations", (state.get("observations") or 0) >= 600, str(state.get("observations")))
        as_of = state.get("asOf")
        try:
            age_minutes = (datetime.now(timezone.utc) - datetime.fromisoformat(as_of.replace("Z", "+00:00"))).total_seconds() / 60
        except Exception:  # noqa: BLE001
            age_minutes = None
        check("published as_of is a valid UTC instant", age_minutes is not None, str(as_of))
        if args.max_age_minutes:
            check(
                "published as_of is inside the freshness budget",
                age_minutes is not None and age_minutes <= args.max_age_minutes,
                f"age={age_minutes:.1f}m budget={args.max_age_minutes}m",
            )

        module_surfaces = {
            "1": "document.querySelectorAll('#waterfall > *').length >= 10",
            "2": "(document.querySelectorAll('#flow-map canvas, #flow-map svg').length > 0) && document.querySelectorAll('#chokepoint-list > *').length > 0",
            "3": "document.querySelectorAll('#swimlane > *').length >= 10 || document.querySelector('#swimlane-note').textContent.indexOf('PIT_MISSING') >= 0",
            "4": "document.querySelectorAll('#matrix-table tbody tr').length >= 6 && document.querySelectorAll('#matrix-table .matrix-cell').length >= 36",
            "5": "document.querySelectorAll('#telemetry-heatmap .telemetry-cell').length >= 49 && document.querySelector('#telemetry-canvas').width > 0",
            "6": "document.querySelectorAll('#dag g[role=button]').length >= 30",
            "7": "document.querySelectorAll('#sparkline circle').length >= 2 && document.querySelectorAll('#anomaly-scatter circle').length >= 2",
            "8": "document.querySelectorAll('#alpha-trajectory path').length > 0 && document.querySelectorAll('#tail-ridge > *').length > 0 && document.querySelectorAll('#hallucination-barometer > *').length > 0",
        }
        modules = cdp.js(
            """(() => Array.from(document.querySelectorAll('.module[data-module]')).map(section => ({
              id: section.getAttribute('data-module'),
              title: (section.querySelector('h2') || {}).textContent || '',
              status: (section.querySelector('[data-status]') || {}).textContent || '',
              text: section.innerText || '',
              height: section.getBoundingClientRect().height
            })))()"""
        )
        check("all eight module sections exist", len(modules) == 8, str(len(modules)))
        for module in modules:
            mid = module["id"]
            check(f"module {mid} has a title", bool(module["title"].strip()), module["title"][:80])
            check(
                f"module {mid} has observed or explicit PIT status",
                bool(module["status"].strip()) and "ACCESS_CONSTRAINT" not in module["status"],
                module["status"].strip(),
            )
            check(f"module {mid} renders substantive content", len(module["text"].strip()) >= 80 and module["height"] > 80,
                  f"chars={len(module['text'])} height={module['height']:.0f}")
            check(f"module {mid} visual surface is populated", bool(cdp.js(module_surfaces[mid])))

        chips = cdp.js(
            "Array.from(document.querySelectorAll('#archetype-chips .archetype-chip')).map(e => ({metric:e.getAttribute('data-metric'), archetype:e.getAttribute('data-archetype')}))"
        )
        check("five archetype chips are present", len(chips) == 5 and {c["archetype"] for c in chips} == {"A", "B", "C", "D", "E"}, json.dumps(chips))

        def center(selector, index):
            return cdp.js(
                f"(() => {{ const e = document.querySelectorAll({json.dumps(selector)})[{index}]; if (!e) return null;"
                " document.documentElement.style.scrollBehavior='auto';"
                " const r0=e.getBoundingClientRect(); window.scrollTo(0, window.scrollY + r0.top - window.innerHeight/2);"
                " const r=e.getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height/2]; })()"
            )

        for index, chip in enumerate(chips):
            cdp.js("document.getElementById('tooltip').hidden = true")
            point = center("#archetype-chips .archetype-chip", index)
            if not point:
                check(f"archetype {chip['archetype']} chip is hoverable", False, "not found")
                continue
            cdp.send("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=5)
            time.sleep(0.2)
            point = center("#archetype-chips .archetype-chip", index)
            cdp.send("Input.dispatchMouseEvent", type="mouseMoved", x=point[0], y=point[1])
            loaded = wait_js(
                cdp,
                "!!(document.querySelector('#tooltip .archetype-tooltip[data-loaded=true]'))",
                args.timeout,
            )
            payload = cdp.js(
                """(() => { const t = document.querySelector('#tooltip .archetype-tooltip');
                  if (!t) return null; return {
                    archetype: t.getAttribute('data-archetype'), loaded: t.getAttribute('data-loaded'),
                    text: t.innerText, citations: t.querySelectorAll('.tooltip-citations li').length,
                    groundingRows: t.querySelectorAll('.tooltip-table tbody tr').length,
                    badges: Array.from(t.querySelectorAll('.tooltip-badges span')).map(e => e.textContent)
                  }; })()"""
            )
            ok = bool(loaded and payload and payload["archetype"] == chip["archetype"] and payload["loaded"] == "true")
            check(f"archetype {chip['archetype']} tooltip resolves", ok, (payload or {}).get("text", "")[:100])
            if payload:
                check(f"archetype {chip['archetype']} cites PIT evidence", payload["citations"] >= 3, str(payload["citations"]))
                check(f"archetype {chip['archetype']} exposes grounding audit", payload["groundingRows"] >= 6, str(payload["groundingRows"]))
                check(
                    f"archetype {chip['archetype']} exposes provenance badges",
                    len(payload["badges"]) >= 4 and payload["badges"][0].startswith("PIT:"),
                    " | ".join(payload["badges"])[:160],
                )
                check(
                    f"archetype {chip['archetype']} has no undefined rendering",
                    "undefined" not in payload["text"].lower() and "null" not in payload["text"].lower(),
                    payload["text"][:120],
                )

        initial_drawer = cdp.js("document.getElementById('provenance-drawer').getAttribute('aria-hidden')")
        if initial_drawer == "false":
            cdp.js("document.getElementById('drawer-toggle').click()")
            time.sleep(0.2)
        cdp.js("document.getElementById('drawer-toggle').click()")
        time.sleep(0.5)
        drawer = cdp.js(
            """(() => { const d=document.getElementById('provenance-drawer'); return {
              hidden:d.getAttribute('aria-hidden'), open:d.classList.contains('open'),
              expanded:document.getElementById('drawer-toggle').getAttribute('aria-expanded'),
              state:window.__LNG_DSS_STATE__ ? window.__LNG_DSS_STATE__.drawerOpen : null,
              cards:d.querySelectorAll('.citation-card').length, text:d.innerText || ''
            }; })()"""
        )
        check("provenance drawer opens", drawer["hidden"] == "false" and drawer["open"], json.dumps({k: drawer[k] for k in ("hidden", "open", "expanded", "state")}))
        check("provenance drawer renders citations", drawer["cards"] >= 3, str(drawer["cards"]))

        cdp.js("window.scrollTo(0,0)")
        time.sleep(0.5)
        shot = cdp.send("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        if shots:
            (shots / "lng_dss_modules.png").write_bytes(base64.b64decode(shot["data"]))

        cdp.drain(0.5)
        exceptions = [e for e in cdp.events if e.get("method") == "Runtime.exceptionThrown"]
        console_errors = [
            e for e in cdp.events
            if e.get("method") == "Log.entryAdded" and e.get("params", {}).get("entry", {}).get("level") == "error"
        ]
        check("no uncaught browser exceptions", not exceptions, str(len(exceptions)))
        check("no browser console errors", not console_errors,
              "; ".join(e["params"]["entry"].get("text", "") for e in console_errors[:3])[:300])
    except Exception as exc:  # noqa: BLE001
        fails.append(f"FAIL  harness error  {type(exc).__name__}: {exc}")
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()

    for line in notes + fails:
        print(line)
    print(f"RESULT {'PASS' if not fails else 'FAIL'} checks={len(notes) + len(fails)} failed={len(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
