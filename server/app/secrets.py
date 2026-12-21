"""OS keychain secret storage. Secrets never touch disk or logs."""

import json

import keyring

SERVICE = "research4dummies"
OAUTH_TOKENS_KEY = "oauth-claude:tokens"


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


def delete_secret(key: str) -> None:
    """Remove a secret; one that was never stored counts as removed."""
    try:
        keyring.delete_password(SERVICE, key)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.KeyringError as exc:
        raise KeychainUnavailable(str(exc)) from exc


def set_oauth_tokens(tokens: dict) -> None:
    set_secret(OAUTH_TOKENS_KEY, json.dumps(tokens))


def get_oauth_tokens() -> dict | None:
    """The stored OAuth tokens; None when there are none, or what is stored is not a
    token set (an entry another tool left under this name): then the provider is
    simply not connected, not an error on every request."""
    raw = get_secret(OAUTH_TOKENS_KEY)
    if not raw:
        return None
    try:
        tokens = json.loads(raw)
    except ValueError:
        return None
    return tokens if isinstance(tokens, dict) else None
