"""OS keychain secret storage. Secrets never touch disk or logs."""

import json

import keyring

SERVICE = "research4dummies"


class KeychainUnavailable(Exception):
    pass


def _backend():
    try:
        keyring.get_keyring()
        return keyring.get_keyring()
    except Exception as exc:  # pragma: no cover
        raise KeychainUnavailable(str(exc)) from exc


def set_secret(key: str, value: str) -> None:
    try:
        keyring.set_password(SERVICE, key, value)
    except keyring.errors.KeyringError as exc:
        raise KeychainUnavailable(
            f"OS keychain unavailable ({exc}); install/enable a keyring backend "
            "(e.g. gnome-keyring) and retry"
        ) from exc


def get_secret(key: str) -> str | None:
    try:
        return keyring.get_password(SERVICE, key)
    except keyring.errors.KeyringError as exc:
        raise KeychainUnavailable(str(exc)) from exc


def set_oauth_tokens(tokens: dict) -> None:
    set_secret("oauth-claude:tokens", json.dumps(tokens))


def get_oauth_tokens() -> dict | None:
    raw = get_secret("oauth-claude:tokens")
    return json.loads(raw) if raw else None
