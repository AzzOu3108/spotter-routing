"""Guard: the domain stays pure Python (DEV-7).

`trips/domain/` holds the business rules. It must not import Django, DRF, an HTTP
client, or the app's own outer layers (api, services, providers, config), so the
rules can be tested and reused without a framework or a network. This test reads
every module's source and checks each import against an allowlist, so a new
dependency has to be added here on purpose.
"""

import ast
import sys
from pathlib import Path

import pytest

DOMAIN_PACKAGE = "trips.domain"
DOMAIN_DIR = Path(__file__).resolve().parents[1] / "domain"

# Third-party packages the domain may use. timezonefinder is pure Python data
# lookup (no network); it maps a checkpoint to its US time zone.
ALLOWED_THIRD_PARTY = frozenset({"timezonefinder"})

# Standard-library modules that reach the network: the domain gets weather and
# routes from providers, never by itself.
FORBIDDEN_STDLIB = frozenset({"urllib.request", "http.client", "socket", "ssl"})


def imported_modules(source: str, package: str) -> list[tuple[int, str]]:
    """Every module a source imports, as (line, absolute dotted name).

    Walks the whole tree, so imports inside functions and under TYPE_CHECKING
    count too. Relative imports are resolved against `package`, the package the
    source belongs to.
    """
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                name = ".".join([*base, node.module] if node.module else base)
            else:
                name = node.module or ""
            found.append((node.lineno, name))
    return found


def is_allowed(name: str) -> bool:
    if any(name == bad or name.startswith(f"{bad}.") for bad in FORBIDDEN_STDLIB):
        return False
    if name == DOMAIN_PACKAGE or name.startswith(f"{DOMAIN_PACKAGE}."):
        return True
    top = name.split(".", 1)[0]
    return top in sys.stdlib_module_names or top in ALLOWED_THIRD_PARTY


def violations(source: str, module: str, package: str = DOMAIN_PACKAGE) -> list[str]:
    return [
        f"{module} line {line}: imports {name}"
        for line, name in imported_modules(source, package)
        if not is_allowed(name)
    ]


def domain_modules() -> dict[str, tuple[str, str]]:
    """Dotted module name -> (its package, source), for every .py under trips/domain/."""
    modules = {}
    for path in sorted(DOMAIN_DIR.rglob("*.py")):
        folder = path.relative_to(DOMAIN_DIR).parent.parts
        package = ".".join([DOMAIN_PACKAGE, *folder])
        module = package if path.stem == "__init__" else f"{package}.{path.stem}"
        modules[module] = (package, path.read_text(encoding="utf-8"))
    return modules


def test_the_domain_imports_only_the_standard_library_and_itself() -> None:
    problems = [
        problem
        for module, (package, source) in domain_modules().items()
        for problem in violations(source, module, package)
    ]
    assert problems == [], "The domain must stay pure Python:\n" + "\n".join(problems)


def test_the_scan_covers_the_domain_modules() -> None:
    # Guards the guard: a wrong path would find nothing and pass silently.
    found = domain_modules()
    for expected in ("checkpoints", "eta", "risk", "ranking", "corridor", "timezones"):
        assert f"{DOMAIN_PACKAGE}.{expected}" in found
    assert DOMAIN_PACKAGE in found


@pytest.mark.parametrize(
    "source",
    [
        "import django",
        "from django.conf import settings",
        "from rest_framework import serializers",
        "from requests import get",
        "import httpx",
        "from trips.providers import tomtom",
        "from trips.services.analyze import analyze_trip",
        "from trips.api import views",
        "from config import settings",
        "from ..providers import tomtom",
        "from .. import api",
        "import urllib.request",
        "from http.client import HTTPSConnection",
        "import socket",
        "def later():\n    import django",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from trips.api import views",
    ],
)
def test_a_forbidden_import_is_reported(source: str) -> None:
    assert violations(source, f"{DOMAIN_PACKAGE}.sample") != []


@pytest.mark.parametrize(
    "source",
    [
        "import math",
        "from datetime import UTC, datetime",
        "import importlib.resources",
        "from urllib.parse import urlencode",
        "from timezonefinder import TimezoneFinder",
        "from trips.domain.models import Route",
        "from .models import Route",
        "from . import geo",
    ],
)
def test_an_allowed_import_passes(source: str) -> None:
    assert violations(source, f"{DOMAIN_PACKAGE}.sample") == []


def test_a_violation_names_the_module_line_and_import() -> None:
    assert violations("import math\nimport django", f"{DOMAIN_PACKAGE}.risk") == [
        "trips.domain.risk line 2: imports django"
    ]
