"""Django settings for the Spotter weather-aware truck routing backend.

All environment-specific values come from environment variables (optionally loaded
from ``backend/.env`` for local development). See ``.env.example`` for every name.
Real environment variables always take precedence over the .env file.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from config.env import env_bool, env_int, env_list, env_str
from spa.build import is_hashed_asset

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env", override=False)
ENV = os.environ

# --- Core security ---------------------------------------------------------------

DEBUG = env_bool(ENV, "DJANGO_DEBUG", default=False)

SECRET_KEY = env_str(ENV, "DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is false. See backend/.env.example."
        )
    # Local development only; never used when DEBUG is off.
    SECRET_KEY = "django-insecure-local-development-only-key"  # noqa: S105

ALLOWED_HOSTS = env_list(ENV, "ALLOWED_HOSTS", default=["localhost", "127.0.0.1"] if DEBUG else [])
# Render sets this to the service's own host name (<name>.onrender.com), which its health
# check also uses. Reading it means the host name need not be known before the first
# deploy (DEV-27).
RENDER_EXTERNAL_HOSTNAME = env_str(ENV, "RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool(ENV, "DJANGO_SECURE_SSL_REDIRECT", default=True)
    # Starts at one hour; raise it once the site is known to stay on HTTPS.
    SECURE_HSTS_SECONDS = env_int(ENV, "DJANGO_SECURE_HSTS_SECONDS", default=3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
    # A platform's health check may call the app over plain HTTP from inside its
    # network; it must get 200, not a redirect to HTTPS.
    SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Most PaaS hosts terminate TLS at a proxy and forward this header.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# HSTS preload binds a whole domain and its subdomains to HTTPS for months, and a shared
# hosting subdomain can't be submitted to the preload list. A deliberate choice, not an
# oversight.
SILENCED_SYSTEM_CHECKS = ["security.W021"]

# --- Application -------------------------------------------------------------------

# Stateless API: no admin, sessions or messages (out of scope per spec v1.0 §1).
# contenttypes and auth stay installed because Django REST framework imports them.
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "trips",
    "spa",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Serves the frontend build (WHITENOISE_ROOT) before any view runs.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Gzips what the views return (DEV-33): the analysis JSON shrinks about 4x. Below
    # WhiteNoise, which sends its own pre-built gzip copies of the frontend files.
    # BREACH needs a secret in a compressed response next to attacker-chosen text; these
    # responses carry none (no CSRF token, session, cookie or key), only public data and
    # the request's own input.
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# No application models; the database only backs Django internals and the test runner.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# --- Frontend (production build) --------------------------------------------------------

# In production Django serves the React build on the API's origin (DEV-34): WhiteNoise
# serves its files at the root URL, and spa.views returns index.html for page paths.
# In development Vite serves the app, and the build may not exist. There is no
# collectstatic: the API has no static files of its own (no admin, JSON renderer only).
FRONTEND_DIST_DIR = Path(
    env_str(ENV, "FRONTEND_DIST_DIR", default=str(BASE_DIR.parent / "frontend" / "dist"))
)
WHITENOISE_ROOT = FRONTEND_DIST_DIR if FRONTEND_DIST_DIR.is_dir() else None
WHITENOISE_IMMUTABLE_FILE_TEST = is_hashed_asset

# --- Django REST framework ---------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    # JSONParser, plus Django's DATA_UPLOAD_MAX_MEMORY_SIZE limit (2.5 MB), which DRF skips.
    "DEFAULT_PARSER_CLASSES": ["trips.api.parsers.SizeLimitedJSONParser"],
    # Public, read-only analysis API with no user accounts (spec v1.0 §1).
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    # Every error, DRF's own included, uses one JSON format (trips/api/errors.py).
    "EXCEPTION_HANDLER": "trips.api.errors.api_exception_handler",
}

# --- Cache ------------------------------------------------------------------------------

# In-process cache for provider responses (spec v1.1 §F). Each gunicorn worker process has
# its own copy (gunicorn.conf.py): a forecast cached by one worker is fetched again by
# another. Threads within a worker share it.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "spotter-routing",
    }
}

# --- External providers ---------------------------------------------------------------

# Routing and geocoding provider. "fixture" replays recorded dev data (spec v1.0 §16).
ROUTING_PROVIDERS = ("tomtom", "fixture")
ROUTING_PROVIDER = env_str(ENV, "ROUTING_PROVIDER", default="fixture")
if ROUTING_PROVIDER not in ROUTING_PROVIDERS:
    raise ImproperlyConfigured(
        f"ROUTING_PROVIDER must be one of {', '.join(ROUTING_PROVIDERS)}; got {ROUTING_PROVIDER!r}"
    )
if ROUTING_PROVIDER == "fixture" and not DEBUG:
    # A labelled dev fixture must never reach production by accident.
    raise ImproperlyConfigured(
        "ROUTING_PROVIDER=fixture is for local development only and needs DJANGO_DEBUG=true. "
        "Set ROUTING_PROVIDER=tomtom in production."
    )
ROUTING_API_KEY = env_str(ENV, "ROUTING_API_KEY")
if ROUTING_PROVIDER == "tomtom" and not ROUTING_API_KEY:
    raise ImproperlyConfigured(
        "ROUTING_API_KEY must be set when ROUTING_PROVIDER=tomtom. See backend/.env.example."
    )

# Max unique weather grid cells requested per analysis (checkpoints + corridor).
# Open-Meteo counts each location as at least one call (measured 2026-12-07).
WEATHER_LOCATION_BUDGET = env_int(ENV, "WEATHER_LOCATION_BUDGET", default=250)

# --- Logging -----------------------------------------------------------------------------

# Values the logging filter replaces with <REDACTED> wherever they appear.
LOG_REDACTED_VALUES = [ROUTING_API_KEY]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_secrets": {"()": "config.logging_filters.RedactSecretsFilter"}},
    "formatters": {
        "keyvalue": {"format": "level=%(levelname)s logger=%(name)s msg=%(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "keyvalue",
            "filters": ["redact_secrets"],
        },
    },
    "root": {"handlers": ["console"], "level": env_str(ENV, "DJANGO_LOG_LEVEL", default="INFO")},
    "loggers": {
        # Replace Django's default handlers so its records are logged once, and only
        # through the redacting handler (its built-in console handler has no filter).
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
