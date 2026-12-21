"""Provider management endpoints (api-key, local, oauth-claude PKCE, disconnect)."""

import base64
import hashlib
import json
import os
import secrets as pysecrets
import threading
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .. import config_store, secrets
from ..secrets import KeychainUnavailable

router = APIRouter(prefix="/api/providers")

OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-e1d3-e3b5f0f2f47e"
OAUTH_AUTHORIZE_URL = "https://claude.ai/oauth/authorize"
OAUTH_TOKEN_URL = "https://console.anthropic.com/v1/oauth/token"
REDIRECT_URI = "http://localhost:8110/api/providers/oauth-claude/callback"
OAUTH_DEFAULT_MODEL = "claude-sonnet-4-20250514"
# an access token this close to its expiry is refreshed before use
OAUTH_EXPIRY_MARGIN = 300

# pending oauth flow state (single user, local app)
_pending: dict = {"state": None, "verifier": None, "detail": None}
# why the stored oauth tokens could not be used last time (None = no known problem)
_oauth_error: str | None = None
_oauth_lock = threading.Lock()
# connected providers whose credentials the provider itself rejected on a request:
# config alone cannot tell, a validated key can be revoked afterwards
_auth_failed: dict[str, str] = {}
AUTH_FAILED_DETAIL = "The provider rejected the stored credentials (HTTP 401); reconnect"
# the last connector built for api-key / local, with the config it was built from: reusing it
# keeps the HTTP connection open between turns instead of a new TLS handshake per message.
# oauth-claude is not cached: its access token is checked for refresh on every request.
_connector: list[tuple[str, object]] = []


def _forget_connector() -> None:
    _connector.clear()


class ProviderError(Exception):
    """The active provider is configured, but its stored credentials are missing or unusable."""


def _oauth_status() -> dict:
    if _pending["state"]:
        return {"state": "pending"}
    if _oauth_error:
        return {"state": "error", "detail": _oauth_error}
    try:
        tokens = secrets.get_oauth_tokens()
    except KeychainUnavailable as exc:
        return {"state": "error", "detail": f"OS keychain unavailable: {exc}"}
    if tokens:
        return {"state": "connected"}
    if _pending["detail"]:
        return {"state": "error", "detail": _pending["detail"]}
    return {"state": "idle"}


def _row(kind: str, cfg: dict) -> dict:
    stored = cfg.get(kind) or {}
    configured = bool(stored)
    row = {
        "type": kind,
        "connected": configured and kind not in _auth_failed,
        "model": stored.get("model"),
        "base_url": stored.get("base_url"),
    }
    if kind == "api-key":
        row["provider"] = stored.get("provider")
    if configured and kind in _auth_failed:
        row["detail"] = _auth_failed[kind]
    return row


@router.get("")
def list_providers() -> dict:
    cfg = config_store.read_config()
    oauth = _oauth_status()
    return {
        "active": cfg.get("active"),
        "providers": [
            _row("api-key", cfg),
            _row("local", cfg),
            {
                "type": "oauth-claude",
                "connected": oauth["state"] == "connected",
                "detail": oauth.get("detail"),
            },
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
    _auth_failed.pop("api-key", None)
    _forget_connector()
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
    _auth_failed.pop("local", None)
    _forget_connector()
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
    _pending["detail"] = None  # a new attempt clears the last one's error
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


def _oauth_token_request(payload: dict) -> dict:
    """One call to the OAuth token endpoint, for the code exchange and for a refresh."""
    resp = httpx.post(OAUTH_TOKEN_URL, json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()


def _store_oauth_tokens(response: dict) -> dict:
    """Put a token response in the keychain, adding the absolute expiry time."""
    tokens = {**response, "expires_at": int(time.time()) + int(response.get("expires_in") or 0)}
    secrets.set_oauth_tokens(tokens)
    return tokens


def _oauth_access_token() -> str | None:
    """The stored access token, refreshed first when it is due to expire.

    None when there is none or it cannot be refreshed; the reason is then in `_oauth_error`.
    """
    global _oauth_error
    with _oauth_lock:
        _oauth_error = None
        tokens = secrets.get_oauth_tokens()
        if not tokens:
            return None
        expires_at = tokens.get("expires_at")
        if expires_at is None or time.time() >= expires_at - OAUTH_EXPIRY_MARGIN:
            if not tokens.get("refresh_token"):
                _oauth_error = "The Claude session expired and has no refresh token; reconnect."
                return None
            try:
                tokens = _store_oauth_tokens(
                    _oauth_token_request(
                        {
                            "grant_type": "refresh_token",
                            "refresh_token": tokens["refresh_token"],
                            "client_id": OAUTH_CLIENT_ID,
                        }
                    )
                )
            except (httpx.HTTPError, KeychainUnavailable, ValueError) as exc:
                _oauth_error = f"The Claude session expired and could not be refreshed ({exc}); reconnect."
                return None
        return tokens.get("access_token")


@router.get("/oauth-claude/callback")
def oauth_callback(code: str, state: str) -> HTMLResponse:
    if state != _pending.get("state") or not _pending.get("verifier"):
        _pending["detail"] = "OAuth state mismatch"
        return HTMLResponse("Authorization failed: state mismatch.", status_code=400)
    try:
        tokens = _oauth_token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "client_id": OAUTH_CLIENT_ID,
                "code_verifier": _pending["verifier"],
            }
        )
    except (httpx.HTTPError, ValueError) as exc:
        _pending["detail"] = f"Token exchange failed: {exc}"
        _pending["state"] = None
        return HTMLResponse("Authorization failed. You can close this tab.", status_code=502)
    try:
        _store_oauth_tokens(tokens)
    except KeychainUnavailable as exc:
        _pending["detail"] = f"Authorization failed: OS keychain unavailable ({exc})"
        _pending["state"] = None
        return HTMLResponse("Authorization failed. You can close this tab.", status_code=502)
    _pending.update(state=None, verifier=None, detail=None)
    _forget_oauth_problem()
    _auth_failed.pop("oauth-claude", None)
    cfg = config_store.read_config()
    cfg.setdefault("oauth-claude", {})
    cfg["active"] = "oauth-claude"
    config_store.write_config(cfg)
    return HTMLResponse("Authorization complete — you can close this tab.")


@router.get("/oauth-claude/status")
def oauth_status() -> dict:
    return _oauth_status()


def _forget_oauth_problem() -> None:
    global _oauth_error
    _oauth_error = None


KINDS = ("api-key", "local", "oauth-claude")


def _configured(kind: str, cfg: dict) -> bool:
    if kind == "oauth-claude":
        return _oauth_status()["state"] == "connected"
    return kind in cfg


def _connected(kind: str, cfg: dict) -> bool:
    """Configured, and not known to have been rejected by its provider."""
    return _configured(kind, cfg) and kind not in _auth_failed


def _after_change(cfg: dict) -> None:
    config_store.write_config(cfg)
    _forget_connector()


@router.post("/{kind}/activate")
def activate(kind: str) -> dict:
    """Make a connected provider the one the agent uses; the others stay connected."""
    cfg = config_store.read_config()
    if kind not in KINDS:
        raise HTTPException(404, f"Unknown provider type: {kind}")
    if not _connected(kind, cfg):
        raise HTTPException(409, f"{kind} is not connected")
    cfg["active"] = kind
    _after_change(cfg)
    return {"ok": True, "active": kind}


@router.post("/{kind}/disconnect")
def disconnect(kind: str) -> dict:
    """Forget one provider: its config entry and its keychain secret. When it was
    the one in use, another connected provider takes over if there is one."""
    cfg = config_store.read_config()
    if kind not in KINDS:
        raise HTTPException(404, f"Unknown provider type: {kind}")
    if not _configured(kind, cfg):
        raise HTTPException(409, f"{kind} is not connected")
    try:
        if kind == "api-key":
            secrets.delete_secret(f"api-key:{cfg[kind]['provider']}")
        elif kind == "oauth-claude":
            secrets.delete_secret(secrets.OAUTH_TOKENS_KEY)
    except KeychainUnavailable as exc:
        raise HTTPException(400, str(exc)) from exc
    cfg.pop(kind, None)
    _auth_failed.pop(kind, None)
    if kind == "oauth-claude":
        _forget_oauth_problem()
        _pending.update(state=None, verifier=None, detail=None)
    if cfg.get("active") == kind:
        cfg["active"] = next((k for k in KINDS if _connected(k, cfg)), None)
        if cfg["active"] is None:
            cfg.pop("active")
    _after_change(cfg)
    return {"ok": True, "active": cfg.get("active")}


def _active_provider() -> str | None:
    return config_store.read_config().get("active")


def mark_auth_failed() -> None:
    """The active provider rejected its stored credentials on a request."""
    active = _active_provider()
    if active:
        _auth_failed[active] = AUTH_FAILED_DETAIL
    _forget_connector()


def clear_auth_failure() -> None:
    """The active provider completed a request, so its credentials work."""
    _auth_failed.pop(_active_provider(), None)


def get_active_connector():
    """Build the connector for the active provider; None when none is configured.

    Raises KeychainUnavailable when the keychain cannot be read and ProviderError
    when the configured provider has no usable stored credentials.
    """
    from ..runtime import build_connector  # local import to avoid cycle at module load

    cfg = config_store.read_config()
    active = cfg.get("active")
    pcfg = cfg.get(active) if active else None
    if pcfg is None:
        return None
    cache_key = json.dumps([active, pcfg], sort_keys=True)
    if active in ("api-key", "local") and _connector and _connector[0][0] == cache_key:
        return _connector[0][1]

    def remember(connector):
        if active in ("api-key", "local"):
            _connector[:] = [(cache_key, connector)]
        return connector

    if active == "api-key":
        provider = pcfg["provider"]
        secret = secrets.get_secret(f"api-key:{provider}")
        if not secret:
            raise ProviderError(f"No API key stored for {provider}; reconnect it in Settings.")
        full_cfg = {"type": "anthropic" if provider == "anthropic" else provider,
                    "model": pcfg["model"], "base_url": pcfg.get("base_url")}
        return remember(build_connector(full_cfg, secret))
    if active == "local":
        return remember(build_connector({"type": "local", "model": pcfg["model"],
                                         "base_url": pcfg["base_url"]}))
    if active == "oauth-claude":
        access_token = _oauth_access_token()
        if not access_token:
            raise ProviderError(_oauth_error or "Claude subscription not connected; connect it in Settings.")
        return build_connector(
            {"type": "oauth-claude", "model": pcfg.get("model", OAUTH_DEFAULT_MODEL)},
            access_token,
        )
    return None
