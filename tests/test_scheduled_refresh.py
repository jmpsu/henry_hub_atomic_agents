import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import run_scheduled_refresh as scheduled  # noqa: E402


def test_start_refresh_returns_new_job(monkeypatch):
    calls = []

    def fake(url, method="GET", payload=None, timeout=30.0):
        calls.append((url, method, payload))
        return 202, {"job_id": "refresh_new"}

    monkeypatch.setattr(scheduled, "request_json", fake)
    job_id, started = scheduled.start_or_join("http://dss", "2026-12-14T00:00:00Z", 4, True)
    assert (job_id, started) == ("refresh_new", True)
    assert calls[0][1] == "POST"
    assert calls[0][2] == {"as_of": "2026-12-14T00:00:00Z", "workers": 4, "warm_tooltips": True}


def test_start_refresh_joins_the_active_job(monkeypatch):
    monkeypatch.setattr(
        scheduled,
        "request_json",
        lambda *args, **kwargs: (
            409,
            {"detail": {"error": "REFRESH_IN_PROGRESS", "job_id": "refresh_active"}},
        ),
    )
    job_id, started = scheduled.start_or_join("http://dss", "2026-12-14T00:00:00Z", 4, True)
    assert (job_id, started) == ("refresh_active", False)


def test_wait_for_terminal_returns_the_complete_state(monkeypatch):
    states = iter(
        [
            (200, {"status": "running", "step": "ingest"}),
            (200, {"status": "running", "step": "cache"}),
            (200, {"status": "complete", "step": "complete", "valuations": 20}),
        ]
    )
    monkeypatch.setattr(scheduled, "request_json", lambda *args, **kwargs: next(states))
    monkeypatch.setattr(scheduled.time, "sleep", lambda _: None)
    result = scheduled.wait_for_terminal("http://dss", "refresh_x", 30, 0)
    assert result["status"] == "complete"
    assert result["valuations"] == 20


def test_wait_for_terminal_times_out(monkeypatch):
    monkeypatch.setattr(scheduled, "request_json", lambda *args, **kwargs: (200, {"status": "running"}))
    monkeypatch.setattr(scheduled.time, "sleep", lambda _: None)
    with pytest.raises(TimeoutError):
        scheduled.wait_for_terminal("http://dss", "refresh_x", 0, 0)
