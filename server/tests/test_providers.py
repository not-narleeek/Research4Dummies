"""Provider config store + endpoints. No real network."""

import json

import pytest
from fastapi.testclient import TestClient

from app import config_store
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def tmp_config(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "cfg" / "config.json")
    return tmp_path


def test_config_roundtrip(tmp_config):
    config_store.write_config({"active": "local", "local": {"model": "m", "base_url": "u"}})
    assert config_store.read_config() == json.loads(config_store.CONFIG_FILE.read_text())
    assert config_store.read_config()["active"] == "local"


def test_providers_shape_when_unconfigured():
    resp = client.get("/api/providers")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"] is None
    types = [p["type"] for p in data["providers"]]
    assert types == ["api-key", "local", "oauth-claude"]
    assert all(p["connected"] is False for p in data["providers"])


def test_api_key_connect_monkeypatched(tmp_config, monkeypatch):
    called = {}

    def fake_validate(model, api_key):
        called["model"] = model
        called["key"] = api_key

    import app.routers.providers as prov

    monkeypatch.setattr(prov, "_validate_anthropic", fake_validate)
    stored = {}
    monkeypatch.setattr(prov.secrets, "set_secret", lambda k, v: stored.setdefault(k, v))

    resp = client.post(
        "/api/providers/api-key",
        json={"provider": "anthropic", "model": "claude-sonnet-4-20250514", "api_key": "sk-test"},
    )
    assert resp.status_code == 200
    assert resp.json()["active"] == "api-key"
    assert called == {"model": "claude-sonnet-4-20250514", "key": "sk-test"}
    assert stored == {"api-key:anthropic": "sk-test"}
    cfg = config_store.read_config()
    assert cfg["active"] == "api-key"
    assert cfg["api-key"]["model"] == "claude-sonnet-4-20250514"


def test_api_key_connect_invalid(monkeypatch):
    import app.routers.providers as prov

    def boom(model, api_key):
        raise RuntimeError("bad key")

    monkeypatch.setattr(prov, "_validate_anthropic", boom)
    monkeypatch.setattr(prov.secrets, "set_secret", lambda k, v: None)
    resp = client.post(
        "/api/providers/api-key", json={"provider": "anthropic", "model": "m", "api_key": "x"}
    )
    assert resp.status_code == 400
    assert "validation failed" in resp.json()["detail"].lower()


def test_local_connect_probe(tmp_config, monkeypatch):
    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            class R:
                def raise_for_status(self):
                    pass

            return R()

    import app.routers.providers as prov

    monkeypatch.setattr(prov.httpx, "AsyncClient", FakeClient)
    resp = client.post(
        "/api/providers/local", json={"base_url": "http://localhost:11434/v1", "model": "llama3"}
    )
    assert resp.status_code == 200
    assert config_store.read_config()["active"] == "local"


def test_disconnect(tmp_config):
    config_store.write_config({"active": "local", "local": {"model": "m", "base_url": "u"}})
    resp = client.post("/api/providers/disconnect")
    assert resp.status_code == 200
    assert config_store.read_config().get("active") is None


def test_oauth_start_and_status(monkeypatch):
    import app.routers.providers as prov

    monkeypatch.setattr(prov.secrets, "get_oauth_tokens", lambda: None)
    resp = client.post("/api/providers/oauth-claude/start")
    assert resp.status_code == 200
    url = resp.json()["authorize_url"]
    assert url.startswith(prov.OAUTH_AUTHORIZE_URL)
    assert "code_challenge_method=S256" in url
    assert "code_challenge" in url

    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "pending"
    # wrong state rejected
    bad = client.get(
        "/api/providers/oauth-claude/callback", params={"code": "c", "state": "nope"}
    )
    assert bad.status_code == 400
    # right state exchanges tokens (monkeypatched network + keychain)
    stored = {}
    monkeypatch.setattr(prov.httpx, "post", lambda *a, **k: type(
        "R", (), {"raise_for_status": lambda s: None, "json": lambda s: {
            "access_token": "at", "refresh_token": "rt", "expires_in": 3600}})())
    monkeypatch.setattr(prov.secrets, "set_oauth_tokens", lambda t: stored.update(t))
    ok = client.get(
        "/api/providers/oauth-claude/callback",
        params={"code": "c", "state": prov._pending["state"]},
    )
    assert ok.status_code == 200
    assert "close this tab" in ok.text.lower()
    assert stored["access_token"] == "at"
    monkeypatch.setattr(prov.secrets, "get_oauth_tokens", lambda: stored)
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "connected"
