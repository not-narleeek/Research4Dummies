"""Reader preferences that are not about one book: how the library shows covers,
whether the companion offers its help."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from .. import config_store

router = APIRouter(prefix="/api/preferences")


class PreferencesIn(BaseModel):
    cover_style: Literal["page1", "art"] | None = None
    companion: bool | None = None  # the companion's offers while reading


def stored() -> dict:
    cfg = config_store.read_config()
    return {"cover_style": cfg.get("cover_style", "page1"), "companion": cfg.get("companion", True)}


@router.get("")
def preferences() -> dict:
    return stored()


@router.put("", status_code=204)
def set_preferences(body: PreferencesIn) -> None:
    """Change what the body names; the rest of the preferences stay as they are."""
    changes = body.model_dump(exclude_none=True)
    config_store.write_config({**config_store.read_config(), **changes})
