"""Reader preferences that are not about one book: how the library shows covers, how
the viewer opens a document and shades its notes, how often the companion offers, how
the agent explains, and the Semantic Scholar key that lifts its rate limit."""

import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import config_store, library, research, secrets
from ..secrets import KeychainUnavailable

router = APIRouter(prefix="/api/preferences")

COLOUR = re.compile(r"#[0-9a-f]{6}")


class PreferencesIn(BaseModel):
    cover_style: Literal["page1", "art"] | None = None
    companion: bool | None = None  # the companion's offers while reading
    companion_gap: Literal[30, 60, 120, 300] | None = None  # seconds between two offers
    page_mode: Literal["single", "double", "continuous"] | None = None  # how a document opens
    note_color: str | None = None  # "#rrggbb" over a kept passage on the page
    worked_color: str | None = None  # the same over a note the agent has added to
    explain_style: str | None = Field(default=None, max_length=600)  # how the reader wants to be explained to

    @field_validator("note_color", "worked_color")
    @classmethod
    def colour_is_hex(cls, value: str | None) -> str | None:
        if value is not None and not COLOUR.fullmatch(value := value.strip().lower()):
            raise ValueError("a colour is written #rrggbb")
        return value


def stored() -> dict:
    cfg = config_store.read_config()
    return {
        "cover_style": cfg.get("cover_style", "page1"),
        "companion": cfg.get("companion", True),
        "companion_gap": cfg.get("companion_gap", 120),
        "page_mode": cfg.get("page_mode", "single"),
        **library.note_colours(),
        "explain_style": cfg.get("explain_style", ""),
        "s2_key_set": research.api_key() is not None,
    }


@router.get("")
def preferences() -> dict:
    return stored()


@router.put("", status_code=204)
def set_preferences(body: PreferencesIn) -> None:
    """Change what the body names; the rest of the preferences stay as they are."""
    changes = body.model_dump(exclude_none=True)
    if "explain_style" in changes:
        changes["explain_style"] = changes["explain_style"].strip()
    config_store.write_config({**config_store.read_config(), **changes})


class S2KeyIn(BaseModel):
    api_key: str = Field(min_length=1)


@router.put("/semantic-scholar-key", status_code=204)
def set_s2_key(body: S2KeyIn) -> None:
    try:
        secrets.set_secret(research.S2_KEY, body.api_key.strip())
    except KeychainUnavailable as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/semantic-scholar-key", status_code=204)
def clear_s2_key() -> None:
    try:
        secrets.delete_secret(research.S2_KEY)
    except KeychainUnavailable as exc:
        raise HTTPException(400, str(exc)) from exc
