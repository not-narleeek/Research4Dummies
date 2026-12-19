"""Shared fixtures: every test gets an isolated config dir, data dir, a fake keychain
and clean in-memory state, so no test can reach the real OS keychain, the user's
config or the real library."""

import json

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import config_store, secrets
from app.main import app
from app.reader_state import reader_state
from app.routers import agent, providers

client = TestClient(app)

META = {
    "title": "",
    "author": "",
    "subject": "",
    "keywords": "",
    "creator": "",
    "producer": "",
    "creationDate": "",
    "modDate": "",
}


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
    monkeypatch.setattr(providers, "_connector", [])
    monkeypatch.setattr(reader_state, "_state", None)
    agent.conversations.clear()
    return keychain


def _make_pdf(path, title="", author="", pages=3, size=(300, 400)):
    """A PDF of blank pages carrying optional title and author metadata."""
    with pymupdf.open() as doc:
        for _ in range(pages):
            doc.new_page(width=size[0], height=size[1])
        doc.set_metadata({**META, "title": title, "author": author})
        doc.save(path)
    return path


@pytest.fixture
def make_pdf():
    return _make_pdf


@pytest.fixture
def folder(tmp_path):
    """An empty folder the test fills with PDFs before importing it."""
    folder = tmp_path / "papers"
    folder.mkdir()
    return folder


@pytest.fixture
def import_folder():
    """Import a folder into the library; returns the endpoint's JSON."""

    def _import(target) -> dict:
        resp = client.post("/api/books/import", json={"path": str(target)})
        assert resp.status_code == 201
        return resp.json()

    return _import
