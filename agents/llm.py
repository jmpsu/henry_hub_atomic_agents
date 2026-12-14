"""Cloudflare Workers AI intelligence layer shared by every agent.

Configuration is explicit and every value can be overridden by environment variable.
Structured tasks use the DeepSeek V4.1 Flash model through the OpenAI-compatible
AI Gateway ``henry-hub-ai-gw`` endpoint, with a 32K context budget and at least 4096 output tokens.
Embeddings use Cloudflare's BGE model. No request is sent to a local inference daemon.

Every call is recorded in ``llm_calls`` (agent, task, model, prompt version, prompt
sha256, latency, ok, error, fallback), so a finding can always be traced to the exact
model invocation - or the deterministic fallback - that produced it.  ``json``
returns ``fallback()`` when the model fails or its answer fails validation and logs
``fallback=1``; ``numbers_grounded`` rejects model text containing numbers absent
from the evidence it was given.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

import httpx

from engine import cloudflare_ai

log = logging.getLogger("agents.llm")


def _env(name: str, default):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return type(default)(v)


def _model(name: str, default: str) -> str:
    value = str(_env(name, default))
    return value if value.startswith("@cf/") else default


def _at_least(name: str, floor: int) -> int:
    return max(int(_env(name, floor)), floor)


CODER_MODEL = _model("HH_CODER_MODEL", cloudflare_ai.MODEL)
REASONING_MODEL = _model("HH_REASONING_MODEL", cloudflare_ai.MODEL)
EMBED_MODEL = _model("HH_EMBED_MODEL", cloudflare_ai.EMBED_MODEL)
CODER_CTX = _at_least("HH_CODER_CTX", cloudflare_ai.CONTEXT_WINDOW)
CODER_TOKENS = _at_least("HH_CODER_TOKENS", cloudflare_ai.MAX_TOKENS)
REASONING_CTX = _at_least("HH_REASONING_CTX", cloudflare_ai.CONTEXT_WINDOW)
REASONING_TOKENS = _at_least("HH_REASONING_TOKENS", cloudflare_ai.MAX_TOKENS)
CHAT_MODEL = _model("HH_CHAT_MODEL", REASONING_MODEL)
CHAT_CTX = _at_least("HH_CHAT_CTX", REASONING_CTX)
CHAT_TOKENS = _at_least("HH_CHAT_TOKENS", REASONING_TOKENS)
KG_MODEL = _model("HH_KG_MODEL", CODER_MODEL)
KG_CTX = _at_least("HH_KG_CTX", CODER_CTX)
KG_TOKENS = _at_least("HH_KG_TOKENS", CODER_TOKENS)
CONFIG = {
    "extract": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_EXTRACT_TIMEOUT", 300.0)},
    "classify": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_CLASSIFY_TIMEOUT", 300.0)},
    "interpret": {"model": REASONING_MODEL, "num_predict": REASONING_TOKENS, "num_ctx": REASONING_CTX, "timeout": _env("HH_INTERPRET_TIMEOUT", 600.0)},
    "investigate": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_INVESTIGATE_TIMEOUT", 300.0)},
    "triage": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_TRIAGE_TIMEOUT", 300.0)},
    "synthesize": {"model": REASONING_MODEL, "num_predict": REASONING_TOKENS, "num_ctx": REASONING_CTX, "timeout": _env("HH_SYNTH_TIMEOUT", 600.0)},
    "diagnose": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_DIAGNOSE_TIMEOUT", 300.0)},
    "selector_repair": {"model": CODER_MODEL, "num_predict": CODER_TOKENS, "num_ctx": CODER_CTX, "timeout": _env("HH_SELECTOR_REPAIR_TIMEOUT", 300.0)},
    "kg_triplets": {"model": KG_MODEL, "num_predict": KG_TOKENS, "num_ctx": KG_CTX, "timeout": _env("HH_KG_TIMEOUT", 300.0)},
    "embed": {"model": EMBED_MODEL, "num_predict": 0, "num_ctx": _env("HH_EMBED_CTX", 8192), "timeout": _env("HH_EMBED_TIMEOUT", 30.0)},
}
ROUTES = {k: (v["model"], v["num_predict"]) for k, v in CONFIG.items()}
NUM_CTX = _at_least("HH_NUM_CTX", REASONING_CTX)
RETRIES = _env("HH_LLM_RETRIES", 1)


class ModelUnavailable(RuntimeError):
    pass


def ensure(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, agent TEXT, task TEXT, model TEXT, "
                 "prompt_sha256 TEXT, ms INTEGER, ok INTEGER, error TEXT)")
    have = {r[1] for r in conn.execute("PRAGMA table_info(llm_calls)")}
    for col, decl in (("prompt_version", "TEXT"), ("fallback", "INTEGER DEFAULT 0")):
        if col not in have:
            conn.execute(f"ALTER TABLE llm_calls ADD COLUMN {col} {decl}")


def status(client: httpx.Client | None = None) -> dict:
    """Report the configured Workers AI endpoint and whether its token is present."""
    state = cloudflare_ai.status()
    return {
        "ok": state["ok"],
        "provider": state["provider"],
        "url": state["url"],
        "model": state["model"],
        "required": sorted({v["model"] for v in CONFIG.values()}),
        "missing": state["missing"],
        "context_window": state["context_window"],
        "max_tokens": state["max_tokens"],
    }


class LLM:
    def __init__(self, conn: sqlite3.Connection, agent: str, client: httpx.Client | None = None, available: bool = True):
        self.conn, self.agent = conn, agent
        self.client = client or httpx.Client()
        self.available = available
        self.last_source = None
        ensure(conn)

    def _log(self, task, model, prompt, t0, ok, err=None, version="", fallback=False):
        self.conn.execute("INSERT INTO llm_calls(at,agent,task,model,prompt_sha256,ms,ok,error,prompt_version,fallback) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), self.agent, task, model,
                           hashlib.sha256(prompt.encode()).hexdigest(), int((time.time() - t0) * 1000), int(ok), (err or "")[:300], version,
                           int(fallback)))
        self.conn.commit()
        if not ok:
            log.warning("llm %s/%s %s failed: %s%s", self.agent, task, model, err, " (fallback used)" if fallback else "")

    def json(self, task: str, prompt: str, schema: dict, fallback=None, validate=None, version: str = "") -> dict:
        """Schema-constrained generation. validate(out) -> error string or None. On any failure: fallback() if given, else raise."""
        cfg = CONFIG[task]
        model = cfg["model"]
        t0 = time.time()
        try:
            if not self.available:
                raise ModelUnavailable(f"{model} unavailable (status check failed)")
            data = cloudflare_ai.chat(
                [{"role": "system", "content": "Return only a JSON object matching the supplied schema."},
                 {"role": "user", "content": prompt}],
                max_tokens=cfg["num_predict"],
                response_format={"type": "json_schema", "json_schema": {"name": task, "schema": schema, "strict": True}},
                timeout=cfg["timeout"],
                retries=RETRIES,
                client=self.client,
            )
            choice = data["choices"][0]
            text = str(choice["message"].get("content") or "").strip()
            if not text:
                raise ValueError("empty model response")
            if choice.get("finish_reason") == "length":
                raise ValueError(f"model output truncated at num_predict={cfg['num_predict']} tokens")
            out = json.loads(text)
            missing = [k for k in schema.get("required", []) if k not in out]
            if missing:
                raise ValueError(f"model output missing required fields {missing}")
            err = validate(out) if validate else None
            if err:
                raise ValueError(f"model output failed validation: {err}")
            self._log(task, model, prompt, t0, True, version=version)
            self.last_source = "model"
            return out
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            if fallback is None:
                self._log(task, model, prompt, t0, False, msg, version)
                self.last_source = None
                raise
            self._log(task, model, prompt, t0, False, msg, version, fallback=True)
            self.last_source = "fallback"
            return fallback()

    def embed(self, text: str) -> list:
        cfg = CONFIG["embed"]
        t0 = time.time()
        try:
            if not self.available:
                raise ModelUnavailable(f"{cfg['model']} unavailable (status check failed)")
            vector = cloudflare_ai.embed(text, timeout=cfg["timeout"], retries=RETRIES, client=self.client)
            self._log("embed", cfg["model"], text, t0, True)
            return vector
        except Exception as e:  # noqa: BLE001
            self._log("embed", cfg["model"], text, t0, False, f"{type(e).__name__}: {e}")
            raise


_NUM = re.compile(r"(?<![A-Za-z_])[-+]?\d+(?:[.,]\d+)?")


def numbers_grounded(text: str, evidence: str, ignore=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)) -> list:
    """Numbers in `text` that do not appear in `evidence`; empty means all were grounded."""
    have = []
    for n in _NUM.findall(evidence):
        try:
            have.append(abs(float(n.replace(",", ""))))
        except ValueError:
            pass
    bad = []
    for n in _NUM.findall(text):
        k = n.replace(",", "").lstrip("+")
        try:
            v = abs(float(k))
        except ValueError:
            bad.append(n)
            continue
        if v in ignore:
            continue
        d = len(k.split(".")[1]) if "." in k else 0
        if any(abs(round(h, d) - v) < 1e-9 for h in have):
            continue
        bad.append(n)
    return bad
