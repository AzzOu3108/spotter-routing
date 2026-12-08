"""The production build served next to the API: WhiteNoise for files, the app page for pages."""

import gzip
from pathlib import Path

import pytest
from django.test import Client
from pytest_django import Settings

INDEX_HTML = "<!doctype html><title>Weather-Aware Truck Routing</title>"
HASHED_JS = "assets/index-CSMgiIuT.js"


@pytest.fixture
def dist(tmp_path: Path, settings: Settings) -> Path:
    """A small frontend build, served as in production (files scanned once at start)."""
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (tmp_path / "assets").mkdir()
    (tmp_path / HASHED_JS).write_text("console.log('app')")
    settings.FRONTEND_DIST_DIR = tmp_path
    settings.WHITENOISE_ROOT = tmp_path
    settings.WHITENOISE_AUTOREFRESH = False
    return tmp_path


@pytest.mark.parametrize("path", ["/", "/trip", "/some/deep/page/"])
def test_page_paths_get_the_app(dist: Path, path: str) -> None:
    response = Client().get(path)

    assert response.status_code == 200
    assert response["Content-Type"] == "text/html; charset=utf-8"
    assert response.content.decode() == INDEX_HTML
    # Revalidated on every visit, so a new deploy's asset names load at once.
    assert response["Cache-Control"] == "no-cache"


def test_head_gets_the_app_too(dist: Path) -> None:
    assert Client().head("/").status_code == 200


def test_the_app_page_is_read_only(dist: Path) -> None:
    assert Client().post("/").status_code == 405


def test_hashed_assets_are_served_and_cached_for_good(dist: Path) -> None:
    response = Client().get("/" + HASHED_JS)

    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"console.log('app')"
    assert "immutable" in response["Cache-Control"]


def test_files_without_a_hash_are_served_but_not_cached_for_good(dist: Path) -> None:
    response = Client().get("/favicon.svg")

    assert response.status_code == 200
    assert "immutable" not in response.get("Cache-Control", "")


def test_a_build_file_is_served_gzipped_when_a_gzip_copy_exists(dist: Path) -> None:
    # WhiteNoise sends the smallest copy, so the file must be worth compressing.
    script = b"console.log('app');" * 100
    (dist / HASHED_JS).write_bytes(script)
    (dist / (HASHED_JS + ".gz")).write_bytes(gzip.compress(script))

    response = Client().get("/" + HASHED_JS, HTTP_ACCEPT_ENCODING="gzip")

    assert response.status_code == 200
    assert response["Content-Encoding"] == "gzip"
    assert gzip.decompress(b"".join(response.streaming_content)) == script


@pytest.mark.parametrize(
    "path", ["/assets/index-OLDHASH1.js", "/assets/missing.css", "/robots.txt", "/x/y.png"]
)
def test_a_missing_file_is_404_not_the_app(dist: Path, path: str) -> None:
    # The app page in place of JavaScript or CSS would fail as a broken script.
    response = Client().get(path)

    assert response.status_code == 404
    assert INDEX_HTML.encode() not in response.content


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/does-not-exist/"])
def test_api_paths_never_get_the_app(dist: Path, path: str) -> None:
    response = Client().get(path)

    assert response.status_code == 404
    assert INDEX_HTML.encode() not in response.content


def test_the_api_still_answers(dist: Path) -> None:
    response = Client().get("/api/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_without_a_build_page_paths_are_404(tmp_path: Path, settings: Settings) -> None:
    settings.FRONTEND_DIST_DIR = tmp_path / "missing"
    settings.WHITENOISE_ROOT = None

    assert Client().get("/").status_code == 404
