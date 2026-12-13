"""The API serves the built manager app when ADMIN_DIST is set (the real data on this computer)."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


@pytest.fixture
def served(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    (tmp_path / "assets" / "index.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("outside", encoding="utf-8")
    monkeypatch.setenv("ADMIN_DIST", str(tmp_path))
    get_settings.cache_clear()
    yield TestClient(create_app())
    get_settings.cache_clear()


def test_serves_the_app_and_its_files(served):
    assert served.get("/").text.startswith("<!doctype html>")
    assert served.get("/assets/index.js").text == "console.log(1)"
    assert served.get("/favicon.svg").text == "<svg/>"


def test_the_apps_own_addresses_get_the_app(served):
    r = served.get("/customers/c1")
    assert r.status_code == 200 and "<title>app</title>" in r.text


def test_api_addresses_are_never_the_app(served):
    r = served.get("/api/no-such-thing")
    assert r.status_code == 404 and r.json() == {"detail": "not_found"}
    assert served.get("/api/auth/me").status_code in (200, 401)


def test_nothing_outside_the_folder(served):
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "outside" not in served.get(path).text


def test_missing_build_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_DIST", str(tmp_path))
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="npm run build"):
            create_app()
    finally:
        get_settings.cache_clear()


def test_not_served_in_development():
    paths = {getattr(r, "path", "") for r in create_app().routes}
    assert "/{path:path}" not in paths
