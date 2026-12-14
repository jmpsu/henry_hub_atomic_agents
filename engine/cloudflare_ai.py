"""Shared Cloudflare Workers AI client routed through the ``henry-hub-ai-gw`` AI Gateway.

The account credentials are read from the process environment first and then from
``/root/.cloudflare-ai.env`` (override with ``HH_CLOUDFLARE_AI_ENV``).  Secrets are
never logged or returned by :func:`status`.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import httpx

DEFAULT_ACCOUNT_ID = "21fb1c8806d878917a486f564b8df305"
GATEWAY_NAME = "henry-hub-ai-gw"
DEFAULT_USER_AGENT = "henry-hub-atomic-agents/quant-hub-build"
MODEL = "@cf/deepseek-ai/deepseek-v4.1-flash-1017"
EMBED_MODEL = "@cf/baai/bge-base-en-v1.5"
CONTEXT_WINDOW = 32768
MAX_TOKENS = 4096
ENV_FILE = "/root/.cloudflare-ai.env"


def _file_values() -> dict[str, str]:
    path = Path(os.environ.get("HH_CLOUDFLARE_AI_ENV", ENV_FILE))
    try:
        if not path.is_file():
            return {}
        text = path.read_text(encoding="utf-8")
    except OSError:
        # A host may expose the path without read permission (CI runners do).
        # Environment credentials remain authoritative; an unreadable file is simply absent.
        return {}
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def credentials() -> tuple[str, str]:
    """Return ``(account_id, api_token)`` without exposing either value.

    Environment variables are read first. The local credential file is consulted
    only when one of them is absent, so a deployment configured entirely through
    the process environment never touches the filesystem.
    """
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_AI_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        values = _file_values()
        account = account or values.get("CLOUDFLARE_ACCOUNT_ID")
        token = token or values.get("CLOUDFLARE_AI_TOKEN") or values.get("CLOUDFLARE_API_TOKEN")
    return account or DEFAULT_ACCOUNT_ID, token or ""


def base_url(account: str | None = None) -> str:
    """Return the AI Gateway Workers AI base URL, honouring an explicit override."""
    override = os.environ.get("HH_CLOUDFLARE_AI_BASE_URL") or os.environ.get("CLOUDFLARE_AI_GATEWAY_URL")
    if override:
        return override.rstrip("/")
    account = account or credentials()[0]
    gateway = os.environ.get("CLOUDFLARE_AI_GATEWAY_NAME") or GATEWAY_NAME
    return f"https://gateway.ai.cloudflare.com/v1/{account}/{gateway}/workers-ai/v1"


def url(path: str) -> str:
    return f"{base_url().rstrip('/')}/{path.lstrip('/')}"


def status() -> dict[str, Any]:
    account, token = credentials()
    return {
        "ok": bool(account and token),
        "provider": "cloudflare_workers_ai",
        "api": "openai-completions",
        "url": base_url(account),
        "model": MODEL,
        "embed_model": EMBED_MODEL,
        "context_window": CONTEXT_WINDOW,
        "max_tokens": MAX_TOKENS,
        "token_configured": bool(token),
        "missing": [] if token else ["CLOUDFLARE_AI_TOKEN"],
    }


def request(
    path: str,
    body: dict[str, Any],
    *,
    timeout: float = 60.0,
    retries: int = 1,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """POST one JSON request and return the decoded OpenAI-compatible payload."""
    return post_url(url(path), body, timeout=timeout, retries=retries, client=client)


def post_url(
    endpoint: str,
    body: dict[str, Any],
    *,
    timeout: float = 60.0,
    retries: int = 1,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """POST to an absolute endpoint (the gateway uses distinct chat and model paths)."""
    _, token = credentials()
    if not token:
        raise RuntimeError("CLOUDFLARE_AI_TOKEN is not configured")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": os.environ.get("HH_LLM_USER_AGENT") or DEFAULT_USER_AGENT,
        "cf-aig-cache-ttl": os.environ.get("HH_AI_GATEWAY_CACHE_TTL") or "3600",
    }
    active = client or httpx
    last: Exception | None = None
    for attempt in range(max(0, retries) + 1):
        try:
            response = active.post(endpoint, headers=headers, json=body, timeout=timeout)
            if response.status_code == 429 or response.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"HTTP {response.status_code}", request=response.request, response=response
                )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or (
                payload.get("errors") and not payload.get("choices") and not payload.get("data")
            ):
                raise RuntimeError(str(payload.get("errors", payload))[:500])
            return payload
        except httpx.TimeoutException:
            raise
        except (httpx.ConnectError, httpx.HTTPStatusError, httpx.RemoteProtocolError, RuntimeError) as exc:
            last = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    assert last is not None
    raise last


def chat(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = MAX_TOKENS,
    temperature: float = 0.0,
    response_format: dict[str, Any] | None = None,
    logprobs: bool = False,
    top_logprobs: int = 5,
    timeout: float = 60.0,
    retries: int = 1,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": max(MAX_TOKENS, int(max_tokens)),
        "temperature": temperature,
    }
    if response_format is not None:
        body["response_format"] = response_format
    if logprobs:
        body["logprobs"] = True
        body["top_logprobs"] = top_logprobs
    return request("/chat/completions", body, timeout=timeout, retries=retries, client=client)


def embed(text: str, *, timeout: float = 30.0, retries: int = 1, client: httpx.Client | None = None) -> list[float]:
    base = base_url()
    if "/workers-ai/v1" in base:
        # AI Gateway exposes non-OpenAI Workers AI models under /workers-ai/run/<model>.
        endpoint = base.rsplit("/v1", 1)[0] + f"/run/{EMBED_MODEL}"
        body: dict[str, Any] = {"text": [text]}
    else:
        endpoint = url("/embeddings")
        body = {"model": EMBED_MODEL, "input": text}
    payload = post_url(endpoint, body, timeout=timeout, retries=retries, client=client)
    try:
        first = payload["data"][0]
        vector = first["embedding"] if isinstance(first, dict) else first
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Workers AI returned no embedding vector") from exc
    if not vector:
        raise ValueError("empty embedding")
    return [float(value) for value in vector]
