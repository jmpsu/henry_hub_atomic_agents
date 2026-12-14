#!/usr/bin/env python3
"""Run one scheduled end-to-end LNG DSS refresh and wait for its terminal state.

The DSS service owns the fetch -> archive -> solve -> cache -> publish pipeline.
This runner only starts that pipeline on the VPS and converts its result into a
systemd exit status, so a failed or stalled refresh is visible in the journal and
in ``systemctl --failed`` instead of silently ageing the published payload.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

TERMINAL_STATES = {"complete", "failed"}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def request_json(
    url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 30.0
) -> tuple[int, dict[str, Any]]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"error": body[:500]}
        return exc.code, parsed


def start_or_join(base_url: str, as_of: str, workers: int, warm_tooltips: bool) -> tuple[str, bool]:
    status, body = request_json(
        f"{base_url.rstrip('/')}/api/v1/refresh",
        method="POST",
        payload={"as_of": as_of, "workers": workers, "warm_tooltips": warm_tooltips},
    )
    if status == 202:
        return str(body["job_id"]), True
    if status == 409:
        detail = body.get("detail")
        if isinstance(detail, dict) and detail.get("job_id"):
            return str(detail["job_id"]), False
        raise RuntimeError(f"refresh rejected without a joinable job: {body}")
    raise RuntimeError(f"refresh start returned HTTP {status}: {body}")


def wait_for_terminal(
    base_url: str, job_id: str, max_wait_seconds: int, poll_seconds: float
) -> dict[str, Any]:
    deadline = time.monotonic() + max_wait_seconds
    last_step = ""
    while time.monotonic() < deadline:
        status, body = request_json(f"{base_url.rstrip('/')}/api/v1/refresh/{job_id}")
        if status != 200:
            raise RuntimeError(f"refresh poll returned HTTP {status}: {body}")
        step = str(body.get("step", ""))
        if step != last_step:
            print(f"refresh {job_id} step={step} status={body.get('status')}", flush=True)
            last_step = step
        if body.get("status") in TERMINAL_STATES:
            return body
        time.sleep(poll_seconds)
    raise TimeoutError(f"refresh {job_id} did not finish within {max_wait_seconds}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.environ.get("LNG_DSS_URL", "http://127.0.0.1:8099"))
    parser.add_argument("--as-of", default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--no-warm-tooltips", action="store_true")
    parser.add_argument("--max-wait-seconds", type=int, default=1800)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)

    as_of = args.as_of or utc_now()
    try:
        job_id, started = start_or_join(
            args.base_url, as_of, max(1, min(args.workers, 8)), not args.no_warm_tooltips
        )
        print(
            f"refresh job={job_id} action={'started' if started else 'joined-active'} as_of={as_of}",
            flush=True,
        )
        result = wait_for_terminal(args.base_url, job_id, args.max_wait_seconds, args.poll_seconds)
    except Exception as exc:
        print(f"SCHEDULED_REFRESH_FAILED {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1

    print("SCHEDULED_REFRESH_RESULT " + json.dumps(result, sort_keys=True), flush=True)
    if result.get("status") != "complete":
        print(
            f"SCHEDULED_REFRESH_FAILED job={job_id} error={result.get('error')}",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
