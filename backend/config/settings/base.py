"""Settings shared by every environment.

Environment-specific values come from environment variables (see .env.example).
Nothing secret lives in this file. Required values have no default on purpose,
so a missing one stops the app at start-up instead of running insecurely.
"""

from datetime import timedelta
from pathlib import Path

import environ

# This file is backend/config/settings/base.py: parents[2] is backend/, parents[3] is the repo root.
BASE_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BASE_DIR.parent

env = environ.Env()

# Local development: load the repo-root .env if it exists. Real environment variables
# always win, and production injects its variables directly (no file).
_env_file = REPO_ROOT / ".env"
if _env_file.is_file():
    environ.Env.read_env(_env_file)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False  # development.py turns it on
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])

# --- Applications ---------------------------------------------------------------
# One Django app per domain (see README section 4). Apps talk through service
# functions, never by reaching into each other's tables.
LOCAL_APPS = [
    "apps.common",
    "apps.identity",
    "apps.organizations",
    "apps.consent",
    "apps.health_records",
    "apps.data_ingestion",
    "apps.evaluations",
    "apps.conversations",
    "apps.ai_gateway",
    "apps.audit",
]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",  # lets us revoke refresh tokens
    *LOCAL_APPS,
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# The custom user model must be set before the first migration is ever run.
AUTH_USER_MODEL = "identity.User"

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database -------------------------------------------------------------------
# PostgreSQL via DATABASE_URL. ATOMIC_REQUESTS keeps each request all-or-nothing.
DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["ATOMIC_REQUESTS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- API ------------------------------------------------------------------------
# Deny by default: every endpoint needs an authenticated user unless it opts out.
# Authentication is by short-lived access token (see SIMPLE_JWT below).
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # Only views that declare a throttle_scope are limited. The auth endpoints use "auth",
    # to slow down password guessing and mass sign-ups.
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"auth": "10/min", "invitations": "30/hour"},
}

# --- Tokens ---------------------------------------------------------------------
# Short-lived access token plus a longer-lived refresh token. Each refresh issues a
# new refresh token and revokes the old one, and logout revokes it too.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=10)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# --- Email ----------------------------------------------------------------------
# Emails carry no health data. The console backend prints them, for local development.
# To use a real provider, set EMAIL_BACKEND and the EMAIL_* variables in the environment.
# The provider is a vendor under the architecture rules (BAA, or never sees health data).
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Health Buddy <no-reply@localhost>")
# Where the web app lives. Verification links point at it.
FRONTEND_BASE_URL = env("FRONTEND_BASE_URL", default="http://localhost:3000")
EMAIL_VERIFICATION_HOURS = env.int("EMAIL_VERIFICATION_HOURS", default=24)
INVITATION_DAYS = env.int("INVITATION_DAYS", default=7)

# --- Passwords ------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Internationalisation -------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

# --- Logging --------------------------------------------------------------------
# Never log health values or personal identifiers (README section 8).
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
