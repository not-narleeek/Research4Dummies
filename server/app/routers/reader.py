"""Reader state endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel

from ..reader_state import reader_state

router = APIRouter(prefix="/api/reader")


class ReaderStateIn(BaseModel):
    page: int
    page_count: int
    zoom: float
    mode: str  # "single" | "double" | "continuous"
    title: str


@router.post("/state", status_code=204)
def push_state(state: ReaderStateIn) -> None:
    reader_state.set(state.model_dump())
