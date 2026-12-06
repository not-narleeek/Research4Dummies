"""Shared fixtures: every test gets an isolated config dir, data dir, a fake keychain
and clean in-memory state, so no test can reach the real OS keychain, the user's
config or the real library."""

import json

import pytest

from app import config_store, secrets
from app.reader_state import reader_state
from app.routers import agent, providers


class FakeKeychain:
    """In-memory stand-in for the OS keychain."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def set(self, key: str, value: str) -> None:
        self.store[key] = value

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def delete(self, key: str) -> None:
        self.store.pop(key, None)

    def set_tokens(self, tokens: dict) -> None:
        self.set(secrets.OAUTH_TOKENS_KEY, json.dumps(tokens))

    def get_tokens(self) -> dict | None:
        raw = self.get(secrets.OAUTH_TOKENS_KEY)
        return json.loads(raw) if raw else None


@pytest.fixture(autouse=True)
def isolated_app_state(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "cfg" / "config.json")
    monkeypatch.setattr(config_store, "DATA_DIR", tmp_path / "data")
    keychain = FakeKeychain()
    monkeypatch.setattr(secrets, "set_secret", keychain.set)
    monkeypatch.setattr(secrets, "get_secret", keychain.get)
    monkeypatch.setattr(secrets, "delete_secret", keychain.delete)
    monkeypatch.setattr(secrets, "set_oauth_tokens", keychain.set_tokens)
    monkeypatch.setattr(secrets, "get_oauth_tokens", keychain.get_tokens)
    monkeypatch.setattr(providers, "_pending", {"state": None, "verifier": None, "detail": None})
    monkeypatch.setattr(providers, "_oauth_error", None)
    monkeypatch.setattr(providers, "_auth_failed", {})
    monkeypatch.setattr(reader_state, "_state", None)
    agent.conversation.reset()
    return keychain
