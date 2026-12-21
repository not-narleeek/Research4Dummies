"""Provider config store + endpoints. No real network, no real keychain."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app.routers.providers as prov
from app import config_store
from app.main import app
from app.secrets import KeychainUnavailable

client = TestClient(app)

GLM = {"provider": "glm", "model": "glm-5.3-flash", "api_key": "glm-key"}
VALID_TOKENS = {"access_token": "at", "refresh_token": "rt", "expires_at": 4102444800}  # 2100-01-01


class TokenEndpoint:
    """Stand-in for the OAuth token endpoint: records requests, answers in order."""

    def __init__(self, *responses) -> None:
        self.requests: list[dict] = []
        self.responses = list(responses)

    def __call__(self, url, **kwargs):
        self.requests.append({"url": url, **kwargs})
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return httpx.Response(200, json=result, request=httpx.Request("POST", url))


class OAuthRig:
    """oauth-claude as the active provider, `tokens` in the keychain, fakes wired in."""

    def __init__(self, monkeypatch, keychain, tokens, *token_responses) -> None:
        keychain.set_tokens(tokens)
        config_store.write_config({"active": "oauth-claude", "oauth-claude": {}})
        self.endpoint = TokenEndpoint(*token_responses)
        self.built: list[tuple[dict, str | None]] = []
        monkeypatch.setattr(prov.httpx, "post", self.endpoint)
        monkeypatch.setattr(
            "app.runtime.build_connector",
            lambda cfg, secret=None: self.built.append((cfg, secret)) or "connector",
        )

    @property
    def status(self) -> dict:
        return client.get("/api/providers/oauth-claude/status").json()


def api_key_row() -> dict:
    return client.get("/api/providers").json()["providers"][0]


def test_config_roundtrip(isolated_app_state):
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


def test_api_key_connect(isolated_app_state, monkeypatch):
    called = {}

    def fake_validate(model, api_key):
        called["model"], called["key"] = model, api_key

    monkeypatch.setattr(prov, "_validate_anthropic", fake_validate)
    resp = client.post(
        "/api/providers/api-key",
        json={"provider": "anthropic", "model": "claude-sonnet-4-20250514", "api_key": "sk-test"},
    )
    assert resp.status_code == 200
    assert resp.json()["active"] == "api-key"
    assert called == {"model": "claude-sonnet-4-20250514", "key": "sk-test"}
    assert isolated_app_state.store == {"api-key:anthropic": "sk-test"}
    cfg = config_store.read_config()
    assert cfg["active"] == "api-key"
    assert cfg["api-key"]["model"] == "claude-sonnet-4-20250514"


def test_api_key_connect_invalid(isolated_app_state, monkeypatch):
    def boom(model, api_key):
        raise RuntimeError("bad key")

    monkeypatch.setattr(prov, "_validate_anthropic", boom)
    resp = client.post(
        "/api/providers/api-key", json={"provider": "anthropic", "model": "m", "api_key": "x"}
    )
    assert resp.status_code == 400
    assert "validation failed" in resp.json()["detail"].lower()
    assert isolated_app_state.store == {}


def test_api_key_connect_glm_defaults_to_the_mainland_endpoint(isolated_app_state, monkeypatch):
    seen = {}

    def fake_validate(model, base_url, api_key):
        seen.update(model=model, base_url=base_url, key=api_key)

    monkeypatch.setattr(prov, "_validate_openai", fake_validate)
    # an earlier key was rejected on a request: reconnecting has to clear that mark
    config_store.write_config({"active": "api-key", "api-key": {"provider": "glm", "model": "m"}})
    prov.mark_auth_failed()
    assert api_key_row()["connected"] is False

    resp = client.post("/api/providers/api-key", json=GLM)
    assert resp.status_code == 200
    assert seen == {
        "model": "glm-5.3-flash",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "key": "glm-key",
    }
    assert isolated_app_state.store == {"api-key:glm": "glm-key"}
    assert config_store.read_config()["api-key"]["base_url"] == "https://open.bigmodel.cn/api/paas/v4"
    assert api_key_row()["connected"] is True


def test_api_key_connect_glm_keeps_the_endpoint_it_is_given(isolated_app_state, monkeypatch):
    seen = {}

    def fake_validate(model, base_url, api_key):
        seen.update(base_url=base_url)

    monkeypatch.setattr(prov, "_validate_openai", fake_validate)
    coding_plan = "https://api.z.ai/api/coding/paas/v4"
    resp = client.post("/api/providers/api-key", json={**GLM, "base_url": coding_plan})
    assert resp.status_code == 200
    assert seen["base_url"] == coding_plan
    assert config_store.read_config()["api-key"]["base_url"] == coding_plan


def test_api_key_connect_glm_500_explains_the_common_causes(isolated_app_state, monkeypatch):
    def boom(model, base_url, api_key):
        raise RuntimeError("Error code: 500")

    monkeypatch.setattr(prov, "_validate_openai", boom)
    resp = client.post("/api/providers/api-key", json=GLM)
    assert resp.status_code == 400
    assert "Coding Plan" in resp.json()["detail"]
    assert isolated_app_state.store == {}


def test_api_key_connect_rejects_an_unknown_provider(isolated_app_state):
    resp = client.post(
        "/api/providers/api-key", json={"provider": "nope", "model": "m", "api_key": "k"}
    )
    assert resp.status_code == 400
    assert isolated_app_state.store == {}


def test_api_key_without_a_stored_key_cannot_connect(isolated_app_state):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )
    with pytest.raises(prov.ProviderError, match="No API key stored for glm"):
        prov.get_active_connector()


def test_connector_is_reused_until_the_provider_is_reconnected(isolated_app_state, monkeypatch):
    built = []

    def fake_build(provider_cfg, secret=None):
        built.append(secret)
        return f"connector-{len(built)}"

    monkeypatch.setattr("app.runtime.build_connector", fake_build)
    monkeypatch.setattr(prov, "_validate_openai", lambda *a: None)
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )
    isolated_app_state.set("api-key:glm", "old-key")

    # a turn does not rebuild the connector: its connection stays open between messages
    assert prov.get_active_connector() == "connector-1"
    assert prov.get_active_connector() == "connector-1"

    # a 401 drops it, so the next turn does not reuse a connector with rejected credentials
    prov.mark_auth_failed()
    assert prov.get_active_connector() == "connector-2"

    # reconnecting (a new key under the same config) is picked up
    resp = client.post("/api/providers/api-key", json=GLM)
    assert resp.status_code == 200
    assert prov.get_active_connector() == "connector-3"
    assert built == ["old-key", "old-key", "glm-key"]


def test_credentials_rejected_on_a_request_mark_the_provider(isolated_app_state):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )
    assert api_key_row()["connected"] is True
    prov.mark_auth_failed()
    assert api_key_row()["connected"] is False
    assert api_key_row()["detail"] == prov.AUTH_FAILED_DETAIL
    prov.clear_auth_failure()
    assert api_key_row()["connected"] is True


def test_unavailable_keychain_is_reported_not_a_server_error(isolated_app_state, monkeypatch):
    def locked():
        raise KeychainUnavailable("no backend")

    monkeypatch.setattr(prov.secrets, "get_oauth_tokens", locked)
    resp = client.get("/api/providers")
    assert resp.status_code == 200
    assert resp.json()["providers"][2] == {
        "type": "oauth-claude",
        "connected": False,
        "detail": "OS keychain unavailable: no backend",
    }


def test_local_connect_probe(isolated_app_state, monkeypatch):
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

    monkeypatch.setattr(prov.httpx, "AsyncClient", FakeClient)
    resp = client.post(
        "/api/providers/local", json={"base_url": "http://localhost:11434/v1", "model": "llama3"}
    )
    assert resp.status_code == 200
    assert config_store.read_config()["active"] == "local"
    assert client.get("/api/providers").json()["providers"][1]["connected"] is True


def test_disconnect_forgets_one_provider_and_another_takes_over(isolated_app_state):
    config_store.write_config(
        {
            "active": "api-key",
            "api-key": {"provider": "glm", "model": "m", "base_url": "u"},
            "local": {"model": "l", "base_url": "http://localhost:11434/v1"},
            "oauth-claude": {},
        }
    )
    isolated_app_state.set("api-key:glm", "k")
    isolated_app_state.set_tokens({"access_token": "at"})

    # the one in use is forgotten and another connected provider takes over
    resp = client.post("/api/providers/api-key/disconnect")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "active": "local"}
    cfg = config_store.read_config()
    assert set(cfg) == {"active", "local", "oauth-claude"} and cfg["active"] == "local"
    assert isolated_app_state.store == {"oauth-claude:tokens": isolated_app_state.store["oauth-claude:tokens"]}

    resp = client.post("/api/providers/local/disconnect")
    assert resp.json() == {"ok": True, "active": "oauth-claude"}
    resp = client.post("/api/providers/oauth-claude/disconnect")
    assert resp.json() == {"ok": True, "active": None}
    assert config_store.read_config() == {}
    assert isolated_app_state.store == {}
    listed = client.get("/api/providers").json()
    assert listed["active"] is None
    assert [p["connected"] for p in listed["providers"]] == [False, False, False]


def test_activate_switches_the_provider_in_use(isolated_app_state):
    config_store.write_config(
        {
            "active": "api-key",
            "api-key": {"provider": "glm", "model": "m", "base_url": "u"},
            "local": {"model": "l", "base_url": "http://localhost:11434/v1"},
        }
    )
    isolated_app_state.set_tokens({"access_token": "at"})

    assert client.post("/api/providers/local/activate").json() == {"ok": True, "active": "local"}
    assert client.post("/api/providers/oauth-claude/activate").status_code == 200
    assert config_store.read_config()["active"] == "oauth-claude"
    # both stay connected, the api-key row names its provider
    listed = client.get("/api/providers").json()
    assert [p["connected"] for p in listed["providers"]] == [True, True, True]
    assert listed["providers"][0]["provider"] == "glm"


def test_activate_and_disconnect_refuse_what_is_not_connected(isolated_app_state):
    config_store.write_config({"active": "api-key", "api-key": {"provider": "glm", "model": "m"}})
    prov.mark_auth_failed()
    assert client.post("/api/providers/local/activate").status_code == 409
    assert client.post("/api/providers/local/disconnect").status_code == 409
    # credentials the provider rejected cannot be switched to
    assert client.post("/api/providers/api-key/activate").status_code == 409
    assert client.post("/api/providers/nope/disconnect").status_code == 404
    assert config_store.read_config()["active"] == "api-key"


def test_disconnect_reports_an_unavailable_keychain(isolated_app_state, monkeypatch):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )

    def locked(key):
        raise KeychainUnavailable("locked")

    monkeypatch.setattr(prov.secrets, "delete_secret", locked)
    resp = client.post("/api/providers/api-key/disconnect")
    assert resp.status_code == 400
    assert "locked" in resp.json()["detail"]
    # nothing was half-forgotten
    assert config_store.read_config()["active"] == "api-key"


def test_oauth_flow(isolated_app_state, monkeypatch):
    monkeypatch.setattr(
        prov.httpx,
        "post",
        TokenEndpoint({"access_token": "at", "refresh_token": "rt", "expires_in": 3600}),
    )
    started = client.post("/api/providers/oauth-claude/start")
    assert started.status_code == 200
    url = started.json()["authorize_url"]
    assert url.startswith(prov.OAUTH_AUTHORIZE_URL)
    assert "code_challenge_method=S256" in url
    assert "code_challenge" in url
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "pending"

    # a callback with the wrong state is rejected and the started flow stays pending
    bad = client.get("/api/providers/oauth-claude/callback", params={"code": "c", "state": "nope"})
    assert bad.status_code == 400
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "pending"

    ok = client.get(
        "/api/providers/oauth-claude/callback",
        params={"code": "c", "state": prov._pending["state"]},
    )
    assert ok.status_code == 200
    assert "close this tab" in ok.text.lower()
    stored = isolated_app_state.get_tokens()
    assert stored["access_token"] == "at"
    assert stored["expires_at"] == pytest.approx(time.time() + 3600, abs=5)
    assert config_store.read_config()["active"] == "oauth-claude"
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "connected"
    assert client.get("/api/providers").json()["providers"][2]["connected"] is True


def test_oauth_pending_takes_precedence_over_stored_tokens(isolated_app_state, monkeypatch):
    isolated_app_state.set_tokens(VALID_TOKENS)
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "connected"
    client.post("/api/providers/oauth-claude/start")
    # a re-login in progress must not look finished because old tokens are still stored
    assert client.get("/api/providers/oauth-claude/status").json()["state"] == "pending"


def test_oauth_callback_reports_a_failed_token_exchange(isolated_app_state, monkeypatch):
    monkeypatch.setattr(prov.httpx, "post", TokenEndpoint(httpx.ConnectError("down")))
    client.post("/api/providers/oauth-claude/start")
    resp = client.get(
        "/api/providers/oauth-claude/callback",
        params={"code": "c", "state": prov._pending["state"]},
    )
    assert resp.status_code == 502
    assert prov._pending["state"] is None
    status = client.get("/api/providers/oauth-claude/status").json()
    assert status["state"] == "error"
    assert "Token exchange failed" in status["detail"]


def test_oauth_callback_reports_an_unavailable_keychain(isolated_app_state, monkeypatch):
    monkeypatch.setattr(
        prov.httpx,
        "post",
        TokenEndpoint({"access_token": "at", "refresh_token": "rt", "expires_in": 3600}),
    )

    def locked(tokens):
        raise KeychainUnavailable("locked")

    monkeypatch.setattr(prov.secrets, "set_oauth_tokens", locked)
    client.post("/api/providers/oauth-claude/start")
    resp = client.get(
        "/api/providers/oauth-claude/callback",
        params={"code": "c", "state": prov._pending["state"]},
    )
    assert resp.status_code == 502
    detail = client.get("/api/providers/oauth-claude/status").json()["detail"]
    assert "keychain" in detail.lower()
    assert "locked" in detail


def test_oauth_expired_token_is_refreshed_and_rotated(isolated_app_state, monkeypatch):
    expired = {"access_token": "old", "refresh_token": "rt-old", "expires_at": int(time.time()) - 1}
    rig = OAuthRig(
        monkeypatch,
        isolated_app_state,
        expired,
        {"access_token": "new", "refresh_token": "rt-new", "expires_in": 3600},
    )
    assert prov.get_active_connector() == "connector"
    assert rig.built == [({"type": "oauth-claude", "model": prov.OAUTH_DEFAULT_MODEL}, "new")]
    request = rig.endpoint.requests[0]
    assert request["url"] == prov.OAUTH_TOKEN_URL
    assert request["json"] == {
        "grant_type": "refresh_token",
        "refresh_token": "rt-old",
        "client_id": prov.OAUTH_CLIENT_ID,
    }
    stored = isolated_app_state.get_tokens()
    assert stored["access_token"] == "new"
    assert stored["refresh_token"] == "rt-new"  # the old refresh token was rotated away
    assert stored["expires_at"] > time.time()

    # the fresh token is used as it is: no second token request
    assert prov.get_active_connector() == "connector"
    assert len(rig.endpoint.requests) == 1


def test_oauth_token_without_a_stored_expiry_is_refreshed(isolated_app_state, monkeypatch):
    rig = OAuthRig(
        monkeypatch,
        isolated_app_state,
        {"access_token": "old", "refresh_token": "rt-old"},
        {"access_token": "new", "refresh_token": "rt-new", "expires_in": 3600},
    )
    assert prov.get_active_connector() == "connector"
    assert rig.built[0][1] == "new"


def test_oauth_refresh_failure_asks_for_a_new_login(isolated_app_state, monkeypatch):
    expired = {"access_token": "old", "refresh_token": "rt-old", "expires_at": int(time.time()) - 1}
    rig = OAuthRig(monkeypatch, isolated_app_state, expired, httpx.ConnectError("down"))
    with pytest.raises(prov.ProviderError, match="could not be refreshed"):
        prov.get_active_connector()
    assert rig.status["state"] == "error"
    assert "reconnect" in rig.status["detail"]
    assert client.get("/api/providers").json()["providers"][2]["connected"] is False


def test_oauth_valid_token_is_used_without_a_request(isolated_app_state, monkeypatch):
    rig = OAuthRig(monkeypatch, isolated_app_state, VALID_TOKENS)
    # the config entry is written empty by the callback: that must still connect
    assert prov.get_active_connector() == "connector"
    assert rig.built == [({"type": "oauth-claude", "model": prov.OAUTH_DEFAULT_MODEL}, "at")]
    assert rig.endpoint.requests == []


def test_oauth_without_tokens_cannot_connect(isolated_app_state):
    config_store.write_config({"active": "oauth-claude", "oauth-claude": {}})
    with pytest.raises(prov.ProviderError, match="not connected"):
        prov.get_active_connector()
