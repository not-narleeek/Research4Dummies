"""Provider management endpoints (api-key, local, oauth-claude PKCE, disconnect)."""

import base64
import hashlib
import os
import secrets as pysecrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .. import config_store, secrets
from ..providers.adapters import ANTHROPIC_OAUTH_BETA
from ..secrets import KeychainUnavailable

router = APIRouter(prefix="/api/providers")

OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-e1d3-e3b5f0f2f47e"
OAUTH_AUTHORIZE_URL = "https://claude.ai/oauth/authorize"
OAUTH_TOKEN_URL = "https://console.anthropic.com/v1/oauth/token"
REDIRECT_URI = "http://localhost:8110/api/providers/oauth-claude/callback"

# pending oauth flow state (single user, local app)
_pending: dict = {"state": None, "verifier": None, "detail": None}

PROVIDER_TYPES = ["api-key", "local", "oauth-claude"]


def _oauth_status() -> dict:
    tokens = secrets.get_oauth_tokens()
    if tokens:
        return {"state": "connected"}
    if _pending["state"]:
        return {"state": "pending"}
    if _pending["detail"]:
        return {"state": "error", "detail": _pending["detail"]}
    return {"state": "idle"}


@router.get("")
def list_providers() -> dict:
    cfg = config_store.read_config()
    active = cfg.get("active")
    api_cfg = cfg.get("api-key", {})
    local_cfg = cfg.get("local", {})
    return {
        "active": active,
        "providers": [
            {"type": "api-key", "connected": bool(api_cfg), "model": api_cfg.get("model"),
             "base_url": api_cfg.get("base_url")},
            {"type": "local", "connected": bool(local_cfg), "model": local_cfg.get("model"),
             "base_url": local_cfg.get("base_url")},
            {"type": "oauth-claude", "connected": _oauth_status()["state"] == "connected",
             "detail": _oauth_status().get("detail")},
        ],
    }


class ApiKeyIn(BaseModel):
    provider: str  # anthropic | openai | custom | glm
    model: str
    base_url: str | None = None
    api_key: str


def _validate_anthropic(model: str, api_key: str) -> None:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    client.messages.create(
        model=model, max_tokens=8, messages=[{"role": "user", "content": "ping"}]
    )


def _validate_openai(model: str, base_url: str | None, api_key: str) -> None:
    import openai

    client = openai.OpenAI(base_url=base_url, api_key=api_key)
    client.chat.completions.create(
        model=model, max_tokens=8, messages=[{"role": "user", "content": "ping"}]
    )


@router.post("/api-key")
def connect_api_key(body: ApiKeyIn) -> dict:
    if body.provider == "anthropic":
        model, base_url = body.model, None
        validator = lambda: _validate_anthropic(model, body.api_key)
    elif body.provider in ("openai", "custom", "glm"):
        # GLM (Zhipu / z.ai) is OpenAI-compatible; mainland endpoint by default.
        model = body.model
        base_url = body.base_url or (
            "https://open.bigmodel.cn/api/paas/v4" if body.provider == "glm" else None
        )
        validator = lambda: _validate_openai(model, base_url, body.api_key)
    else:
        raise HTTPException(400, f"Unknown provider: {body.provider}")
    try:
        validator()
    except KeychainUnavailable:
        raise
    except Exception as exc:
        msg = f"Provider validation failed: {exc}"
        if body.provider == "glm" and "500" in str(exc):
            msg += (
                " — GLM often returns 500 for an unknown model id (use the lowercase"
                " API id, e.g. glm-5.3-flash) or for a key/endpoint mismatch:"
                " Coding Plan keys must use .../api/coding/paas/v4, standard keys"
                " .../api/paas/v4 (bigmodel.cn mainland vs api.z.ai)."
            )
        raise HTTPException(400, msg) from exc
    try:
        secrets.set_secret(f"api-key:{body.provider}", body.api_key)
    except KeychainUnavailable as exc:
        raise HTTPException(400, str(exc)) from exc
    cfg = config_store.read_config()
    cfg["api-key"] = {"provider": body.provider, "model": model, "base_url": base_url}
    cfg["active"] = "api-key"
    config_store.write_config(cfg)
    return {"ok": True, "active": "api-key"}


class LocalIn(BaseModel):
    base_url: str
    model: str


@router.post("/local")
async def connect_local(body: LocalIn) -> dict:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{body.base_url.rstrip('/')}/models")
            resp.raise_for_status()
    except Exception as exc:
        raise HTTPException(400, f"Local provider probe failed: {exc}") from exc
    cfg = config_store.read_config()
    cfg["local"] = {"model": body.model, "base_url": body.base_url}
    cfg["active"] = "local"
    config_store.write_config(cfg)
    return {"ok": True, "active": "local"}


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge


@router.post("/oauth-claude/start")
def oauth_start() -> dict:
    verifier, challenge = _pkce_pair()
    state = pysecrets.token_urlsafe(24)
    _pending["state"] = state
    _pending["verifier"] = verifier
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "openid profile email",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return {"authorize_url": f"{OAUTH_AUTHORIZE_URL}?{urlencode(params)}"}


@router.get("/oauth-claude/callback")
def oauth_callback(code: str, state: str) -> HTMLResponse:
    if state != _pending.get("state") or not _pending.get("verifier"):
        _pending["detail"] = "OAuth state mismatch"
        return HTMLResponse("Authorization failed: state mismatch.", status_code=400)
    try:
        resp = httpx.post(
            OAUTH_TOKEN_URL,
            json={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "client_id": OAUTH_CLIENT_ID,
                "code_verifier": _pending["verifier"],
            },
            headers={"anthropic-beta": ANTHROPIC_OAUTH_BETA},
            timeout=30,
        )
        resp.raise_for_status()
        secrets.set_oauth_tokens(resp.json())
        _pending["state"] = None
        _pending["verifier"] = None
        cfg = config_store.read_config()
        cfg.setdefault("oauth-claude", {})
        cfg["active"] = "oauth-claude"
        config_store.write_config(cfg)
    except (httpx.HTTPError, KeychainUnavailable, ValueError) as exc:
        _pending["detail"] = f"Token exchange failed: {exc}"
        _pending["state"] = None
        return HTMLResponse("Authorization failed. You can close this tab.", status_code=502)
    return HTMLResponse("Authorization complete — you can close this tab.")


@router.get("/oauth-claude/status")
def oauth_status() -> dict:
    return _oauth_status()


@router.post("/disconnect")
def disconnect() -> dict:
    cfg = config_store.read_config()
    cfg.pop("active", None)
    config_store.write_config(cfg)
    return {"ok": True, "active": None}


def get_active_connector():
    """Build the connector for the active provider, or None."""
    from ..runtime import build_connector  # local import to avoid cycle at module load

    cfg = config_store.read_config()
    active = cfg.get("active")
    if not active:
        return None
    pcfg = cfg.get(active)
    if not pcfg:
        return None
    if active == "api-key":
        provider = pcfg["provider"]
        secret = secrets.get_secret(f"api-key:{provider}")
        full_cfg = {"type": "anthropic" if provider == "anthropic" else provider,
                    "model": pcfg["model"], "base_url": pcfg.get("base_url")}
        return build_connector(full_cfg, secret)
    if active == "local":
        return build_connector({"type": "local", "model": pcfg["model"],
                                "base_url": pcfg["base_url"]})
    if active == "oauth-claude":
        tokens = secrets.get_oauth_tokens()
        if not tokens:
            return None
        return build_connector(
            {"type": "oauth-claude", "model": pcfg.get("model", "claude-sonnet-4-20250514")},
            tokens.get("access_token"),
        )
    return None
