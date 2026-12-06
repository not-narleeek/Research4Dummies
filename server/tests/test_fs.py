"""Folder listing for the app's pickers."""

from fastapi.testclient import TestClient

from app.main import app
from app.routers import fs

client = TestClient(app)


def test_listing_shows_folders_then_pdfs_and_hides_everything_else(tmp_path):
    (tmp_path / "Zeta").mkdir()
    (tmp_path / "alpha").mkdir()
    (tmp_path / "b.PDF").write_bytes(b"x")
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / ".secret").write_text("x")
    (tmp_path / ".hidden.pdf").write_bytes(b"x")

    resp = client.get("/api/fs", params={"path": str(tmp_path)})

    assert resp.status_code == 200
    body = resp.json()
    assert body["path"] == str(tmp_path.resolve())
    assert body["parent"] == str(tmp_path.resolve().parent)
    assert [(e["kind"], e["name"]) for e in body["entries"]] == [
        ("dir", "alpha"),
        ("dir", "Zeta"),
        ("pdf", "a.pdf"),
        ("pdf", "b.PDF"),
    ]


def test_listing_starts_at_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(fs.Path, "home", lambda: tmp_path)

    assert client.get("/api/fs").json()["path"] == str(tmp_path.resolve())


def test_a_path_that_is_not_a_folder_is_not_found(tmp_path):
    file = tmp_path / "file.txt"
    file.write_text("x")

    assert client.get("/api/fs", params={"path": str(file)}).status_code == 404
    assert client.get("/api/fs", params={"path": str(tmp_path / "nowhere")}).status_code == 404
