
import os
import secrets
from pathlib import Path
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ImproperlyConfigured

import dj_database_url
from dotenv import load_dotenv, set_key


BASE_DIR = Path(__file__).resolve().parent.parent

environment_secret_key = os.environ.get("SECRET_KEY")
debug_setting = os.environ.get("DEBUG")
if debug_setting is None or debug_setting.strip().lower() == "true":
    load_dotenv(BASE_DIR / ".env", override=False)

DEBUG = os.environ.get("DEBUG", "True").lower() == "true"

SECRET_KEY = os.environ.get("SECRET_KEY")
if not DEBUG and not environment_secret_key:
    raise ImproperlyConfigured("Set SECRET_KEY in the production environment.")
if not SECRET_KEY:
    SECRET_KEY = secrets.token_urlsafe(50)
    saved, _, _ = set_key(BASE_DIR / ".env", "SECRET_KEY", SECRET_KEY)
    if not saved:
        raise ImproperlyConfigured(
            "Could not persist the generated development SECRET_KEY to .env."
        )

allowed_hosts_setting = os.environ.get("ALLOWED_HOSTS")
if not DEBUG and not allowed_hosts_setting:
    raise ImproperlyConfigured("Set ALLOWED_HOSTS in the production environment.")
ALLOWED_HOSTS = [
    host.strip()
    for host in (allowed_hosts_setting or "localhost,127.0.0.1").split(",")
    if host.strip()
]

try:
    BOOKING_TOKEN_AMOUNT = Decimal(os.environ.get("BOOKING_TOKEN_AMOUNT", "0.00"))
except InvalidOperation as error:
    raise ImproperlyConfigured("BOOKING_TOKEN_AMOUNT must be a decimal amount.") from error
if BOOKING_TOKEN_AMOUNT < 0:
    raise ImproperlyConfigured("BOOKING_TOKEN_AMOUNT cannot be negative.")

GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
RAZORPAY_LIVE_PAYMENTS_ENABLED = (
    os.environ.get("RAZORPAY_LIVE_PAYMENTS_ENABLED", "False").lower() == "true"
)
CLOUDINARY_CLOUD_NAME = os.environ.get("CLOUDINARY_CLOUD_NAME", "")
CLOUDINARY_API_KEY = os.environ.get("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.environ.get("CLOUDINARY_API_SECRET", "")
USE_CLOUDINARY_STORAGE = (
    os.environ.get("USE_CLOUDINARY_STORAGE", "False").lower() == "true"
)
CLOUDINARY_CREDENTIALS_CONFIGURED = all(
    (CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET)
)
CLOUDINARY_STORAGE_ENABLED = (
    USE_CLOUDINARY_STORAGE and CLOUDINARY_CREDENTIALS_CONFIGURED
)
CLOUDINARY_STORAGE_WARNING = ""

if USE_CLOUDINARY_STORAGE and not CLOUDINARY_CREDENTIALS_CONFIGURED:
    if DEBUG:
        CLOUDINARY_STORAGE_WARNING = (
            "Cloudinary credentials are incomplete. Property photos will use "
            "local development storage until all CLOUDINARY_* values are set."
        )
    else:
        raise ImproperlyConfigured(
            "Set all Cloudinary credentials before enabling cloud media storage."
        )
elif DEBUG and not CLOUDINARY_STORAGE_ENABLED:
    CLOUDINARY_STORAGE_WARNING = (
        "Cloudinary storage is not enabled. Property photos are stored locally "
        "for development."
    )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    "apps.api",

    "core",
    "apps.accounts",
    "apps.tenants",
    "apps.owners",
    "apps.rent",
    "apps.properties",
    "apps.bookings",
    "apps.payments",
    "apps.chat",
    "apps.reviews",
    "apps.notifications",
    "apps.subscriptions",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.accounts.middleware.EmailVerificationRequiredMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASE_URL = os.environ.get("DATABASE_URL")

if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=600,
            ssl_require=not DEBUG,
        )
    }
else:
    if not DEBUG:
        raise ImproperlyConfigured(
            "Set DATABASE_URL to a managed PostgreSQL database in production."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

if not DEBUG and DATABASES["default"]["ENGINE"] not in {
    "django.db.backends.postgresql",
    "django.db.backends.postgresql_psycopg2",
}:
    raise ImproperlyConfigured(
        "Production DATABASE_URL must use PostgreSQL."
    )

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.EmailOrUsernameBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

STATICFILES_STORAGE_BACKEND = (
    "django.contrib.staticfiles.storage.StaticFilesStorage"
    if DEBUG
    else "whitenoise.storage.CompressedManifestStaticFilesStorage"
)

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": STATICFILES_STORAGE_BACKEND,
    },
}

if CLOUDINARY_CREDENTIALS_CONFIGURED:
    CLOUDINARY_STORAGE = {
        "CLOUD_NAME": CLOUDINARY_CLOUD_NAME,
        "API_KEY": CLOUDINARY_API_KEY,
        "API_SECRET": CLOUDINARY_API_SECRET,
    }

if CLOUDINARY_CREDENTIALS_CONFIGURED:
    INSTALLED_APPS += ["cloudinary", "cloudinary_storage"]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "PG Room Rental Finder API",
    "DESCRIPTION": "Customer and owner property rental API.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "accounts:home"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)
DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "noreply@pgroomrentalfinder.com",
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    SECURE_SSL_REDIRECT = os.environ.get(
        "SECURE_SSL_REDIRECT", "True"
    ).lower() == "true"

    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = (
        os.environ.get(
            "SECURE_HSTS_INCLUDE_SUBDOMAINS",
            "False",
        ).lower() == "true"
    )
    SECURE_HSTS_PRELOAD = (
        os.environ.get("SECURE_HSTS_PRELOAD", "False").lower() == "true"
    )
    if os.environ.get("TRUST_X_FORWARDED_PROTO", "False").lower() == "true":
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
