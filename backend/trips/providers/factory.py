"""Builds the configured providers from settings (``ROUTING_PROVIDER``).

Services get their providers from these functions and depend only on the interfaces
in ``routing/base.py``, ``geocoding/base.py`` and ``weather/base.py``, never on a
concrete adapter.
"""

from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import ImproperlyConfigured

from trips.providers.geocoding.base import GeocodingProvider
from trips.providers.geocoding.fixture import FixtureGeocodingProvider
from trips.providers.http import shared_session
from trips.providers.routing.base import RoutingProvider
from trips.providers.routing.fixture import FixtureRoutingProvider
from trips.providers.weather.base import WeatherProvider
from trips.providers.weather.open_meteo import OpenMeteoWeatherProvider

FIXTURE = "fixture"


def get_routing_provider() -> RoutingProvider:
    if _provider_name() == FIXTURE:
        return FixtureRoutingProvider()
    raise _not_available("routing")


def get_geocoding_provider() -> GeocodingProvider:
    if _provider_name() == FIXTURE:
        return FixtureGeocodingProvider()
    raise _not_available("geocoding")


def get_weather_provider() -> WeatherProvider:
    """Open-Meteo in every environment: it needs no key, so there is no fixture."""
    return OpenMeteoWeatherProvider(session=shared_session(), cache=caches["default"])


def _provider_name() -> str:
    name = str(settings.ROUTING_PROVIDER)
    # Settings already refuse this at startup; checked again in case settings change
    # at runtime (for example a test override), so a fixture never serves with DEBUG off.
    if name == FIXTURE and not settings.DEBUG:
        raise ImproperlyConfigured("The dev fixture provider cannot be used with DEBUG off")
    return name


def _not_available(kind: str) -> ImproperlyConfigured:
    return ImproperlyConfigured(
        f"No {kind} adapter for ROUTING_PROVIDER={settings.ROUTING_PROVIDER!r} yet"
    )
