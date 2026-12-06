"""Filesystem listing for the app's own folder and file pickers: names and paths of
folders and PDFs only, never file contents."""

from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/fs")


@router.get("")
def list_folder(path: str | None = None) -> dict:
    """The folders and PDFs directly inside `path` (the home folder when omitted)."""
    target = Path(path).expanduser() if path else Path.home()
    if not target.is_dir():
        raise HTTPException(404, f"Not a folder: {path}")
    try:
        children = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError as exc:
        raise HTTPException(403, f"That folder cannot be read: {exc}") from exc
    here = target.resolve()
    return {
        "path": str(here),
        "parent": None if here.parent == here else str(here.parent),
        "entries": [
            {"name": child.name, "path": str(child), "kind": "dir" if child.is_dir() else "pdf"}
            for child in children
            if not child.name.startswith(".")
            and (child.is_dir() or child.suffix.lower() == ".pdf")
        ],
    }
