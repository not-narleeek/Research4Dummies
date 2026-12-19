"""Reader preferences that are not about one book: how the library shows covers."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from .. import config_store

router = APIRouter(prefix="/api/preferences")


class PreferencesIn(BaseModel):
    cover_style: Literal["page1", "art"]


@router.get("")
def preferences() -> dict:
    return {"cover_style": config_store.read_config().get("cover_style", "page1")}


@router.put("", status_code=204)
def set_preferences(body: PreferencesIn) -> None:
    config_store.write_config({**config_store.read_config(), "cover_style": body.cover_style})
