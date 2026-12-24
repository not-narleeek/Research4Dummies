"""The catalog over the library: the projects a paper can be filed under (several at
once), and the bibliography a project exports."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from .. import library

router = APIRouter(prefix="/api/projects")


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    color: str | None = None  # one of the catalog's dots; the first free one when absent

    @field_validator("name")
    @classmethod
    def name_is_a_word(cls, value: str) -> str:
        if not (value := " ".join(value.split())):
            raise ValueError("the project needs a name")
        return value

    @field_validator("color")
    @classmethod
    def color_is_one_of_the_dots(cls, value: str | None) -> str | None:
        if value is not None and value not in library.PROJECT_COLORS:
            raise ValueError("a project's colour is one of the catalog's dots")
        return value


class ProjectPatchIn(ProjectIn):
    name: str | None = Field(default=None, min_length=1, max_length=120)  # only what is named


def _require(project_id: str) -> None:
    if library.get_project(project_id) is None:
        raise HTTPException(404, f"Unknown project: {project_id}")


@router.get("")
def list_projects() -> list[dict]:
    return library.list_projects()


@router.post("", status_code=201)
def create_project(body: ProjectIn) -> dict:
    color = body.color or library.PROJECT_COLORS[len(library.list_projects()) % len(library.PROJECT_COLORS)]
    return library.create_project(body.name, color)


@router.patch("/{project_id}")
def update_project(project_id: str, body: ProjectPatchIn) -> dict:
    project = library.update_project(project_id, body.name, body.color)
    if project is None:
        raise HTTPException(404, f"Unknown project: {project_id}")
    return project


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str) -> None:
    """Forget a project; its papers stay in the library."""
    if not library.delete_project(project_id):
        raise HTTPException(404, f"Unknown project: {project_id}")


@router.get("/{project_id}/bibliography")
def bibliography(project_id: str, format: Literal["bib", "md"] = "bib") -> PlainTextResponse:
    """The project's papers as a bibliography, kept as a download."""
    result = library.bibliography(project_id, format)
    if result is None:
        raise HTTPException(404, f"Unknown project: {project_id}")
    media = "application/x-bibtex" if format == "bib" else "text/markdown"
    return PlainTextResponse(
        result["text"],
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{result["filename"]}"'},
    )
