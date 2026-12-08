from pathlib import Path

from django.core.checks import registry
from pytest_django import Settings

from spa.checks import frontend_build_check


def test_passes_with_a_build(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "index.html").write_text("<!doctype html>")
    settings.FRONTEND_DIST_DIR = tmp_path

    assert frontend_build_check(None) == []


def test_fails_without_a_build(tmp_path: Path, settings: Settings) -> None:
    settings.FRONTEND_DIST_DIR = tmp_path

    [error] = frontend_build_check(None)

    assert error.id == "spa.E001"
    assert str(tmp_path / "index.html") in error.msg
    assert error.is_serious()


def test_runs_only_for_deploy_checks() -> None:
    # In development Vite serves the app, and the build may not exist.
    assert frontend_build_check not in registry.registry.get_checks()
    assert frontend_build_check in registry.registry.get_checks(include_deployment_checks=True)
