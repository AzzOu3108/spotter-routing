"""Settings are evaluated once per process, so production-mode checks run in a subprocess."""

import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _load_settings(
    extra_env: dict[str, str],
    code: str = "from django.conf import settings; print(settings.DEBUG)",
) -> subprocess.CompletedProcess[str]:
    """Run ``code`` after ``django.setup()`` in a fresh process with ``extra_env``."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "ALLOWED_HOSTS"))}
    env.update(extra_env)
    code = "import django; django.setup()\n" + code
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env={**env, "DJANGO_SETTINGS_MODULE": "config.settings"},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_missing_secret_key_with_debug_off_fails_clearly() -> None:
    result = _load_settings({"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": ""})

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "DJANGO_SECRET_KEY must be set" in result.stderr


PRODUCTION_ENV = {
    "DJANGO_DEBUG": "false",
    "DJANGO_SECRET_KEY": "test-only-" + "x" * 60,
    "ALLOWED_HOSTS": "example.com",
    "ROUTING_PROVIDER": "tomtom",
    "ROUTING_API_KEY": "test-only-routing-key",
}


def test_production_settings_load_with_secret_key() -> None:
    result = _load_settings(PRODUCTION_ENV)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_dev_fixture_provider_with_debug_off_fails_at_startup() -> None:
    # DEV-15: the labelled dev fixture must never reach production by accident.
    result = _load_settings({**PRODUCTION_ENV, "ROUTING_PROVIDER": "fixture"})

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "ROUTING_PROVIDER=fixture is for local development only" in result.stderr


def test_dev_fixture_provider_loads_with_debug_on() -> None:
    result = _load_settings({"DJANGO_DEBUG": "true", "ROUTING_PROVIDER": "fixture"})

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"


def test_unknown_routing_provider_fails_at_startup() -> None:
    result = _load_settings({"DJANGO_DEBUG": "true", "ROUTING_PROVIDER": "osrm"})

    assert result.returncode != 0
    assert "ROUTING_PROVIDER must be one of tomtom, fixture" in result.stderr


def test_tomtom_without_an_api_key_fails_at_startup() -> None:
    # An empty value in the environment also stops backend/.env from supplying one.
    result = _load_settings({**PRODUCTION_ENV, "ROUTING_API_KEY": ""})

    assert result.returncode != 0
    assert "ROUTING_API_KEY must be set when ROUTING_PROVIDER=tomtom" in result.stderr


def test_production_redirects_to_https_except_the_health_check() -> None:
    # A platform's health check may use plain HTTP inside its network (DEV-34).
    code = "\n".join(
        [
            "from django.test import Client",
            "client = Client(HTTP_HOST='example.com')",
            "print(client.get('/api/health/').status_code)",
            "print(client.get('/').status_code)",
            "print(client.get('/api/health/', secure=True)['Strict-Transport-Security'])",
        ]
    )

    result = _load_settings(PRODUCTION_ENV, code)

    assert result.returncode == 0, result.stderr
    health, page, hsts = result.stdout.splitlines()
    assert health == "200"
    assert page == "301"
    assert hsts == "max-age=3600; includeSubDomains"


def test_render_host_name_is_allowed() -> None:
    # Render sets RENDER_EXTERNAL_HOSTNAME; its health check uses that host (DEV-27).
    env = {**PRODUCTION_ENV, "RENDER_EXTERNAL_HOSTNAME": "spotter-routing.onrender.com"}
    code = "from django.conf import settings; print(','.join(settings.ALLOWED_HOSTS))"

    result = _load_settings(env, code)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "example.com,spotter-routing.onrender.com"


def test_without_render_only_the_configured_hosts_are_allowed() -> None:
    code = "from django.conf import settings; print(','.join(settings.ALLOWED_HOSTS))"

    result = _load_settings(PRODUCTION_ENV, code)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "example.com"
