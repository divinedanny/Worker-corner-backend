"""
Production settings for WorkersCorner.

Extends base settings with security hardening, connection pooling,
production logging, and performance optimizations.

Usage:
    export DJANGO_SETTINGS_MODULE=workerscorner.settings_prod

Security checklist:
- [x] DEBUG = False
- [x] SECURE_SSL_REDIRECT = True
- [x] HSTS enabled with preload
- [x] Secure cookie flags
- [x] XSS and content-type protection
- [x] Clickjacking protection
- [x] Connection pooling for database
- [x] Rotating file logs
- [x] Celery hardening
"""

import os
from pathlib import Path

from .settings import *

# ── Security ───────────────────────────────────────────────────────────

DEBUG = False

# Hosts must be explicitly set in production
ALLOWED_HOSTS = os.getenv(
    'ALLOWED_HOSTS',
    'api.workerscorner.com,workerscorner.com'
).split(',')

# Force HTTPS
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Secure cookies
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'

CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'

# XSS and content protection
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# HSTS (HTTP Strict Transport Security)
SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Additional security
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ── Database ───────────────────────────────────────────────────────────

# Connection pooling and timeouts
DATABASES['default']['CONN_MAX_AGE'] = 60  # Keep connections open for 60s
DATABASES['default']['OPTIONS'] = {
    'connect_timeout': 10,
    'options': '-c statement_timeout=30000',  # 30s query timeout
}

# ── Cache ──────────────────────────────────────────────────────────────

# Increase Redis connection pool for production load
CACHES['default']['OPTIONS']['CONNECTION_POOL_KWARGS'] = {
    'max_connections': 100,
    'retry_on_timeout': True,
}

# ── Celery ─────────────────────────────────────────────────────────────

# Production queue routing
CELERY_TASK_ROUTES = {
    'apps.payments.*': {'queue': 'payments'},
    'apps.bookings.cron.*': {'queue': 'default'},
    'apps.chat.cron.*': {'queue': 'default'},
    'apps.users.cron.*': {'queue': 'default'},
}

# Result backend with expiry
CELERY_RESULT_EXPIRES = 604800  # 7 days

# Acknowledge late for at-least-once delivery
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1

# ── Logging ────────────────────────────────────────────────────────────

# Ensure log directory exists
LOG_DIR = Path('/var/log/workerscorner')
os.makedirs(LOG_DIR, exist_ok=True)

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'json': {
            'format': '{{"timestamp": "{asctime}", "level": "{levelname}", "module": "{module}", "message": "{message}"}}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'django.log',
            'maxBytes': 10485760,  # 10 MB per file
            'backupCount': 10,  # Keep 10 backup files
            'formatter': 'verbose',
        },
        'error_file': {
            'level': 'ERROR',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'django_error.log',
            'maxBytes': 10485760,  # 10 MB per file
            'backupCount': 10,
            'formatter': 'verbose',
        },
        'celery_file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'celery.log',
            'maxBytes': 10485760,  # 10 MB per file
            'backupCount': 10,
            'formatter': 'verbose',
        },
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['file', 'console', 'error_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['error_file', 'console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.db.backends': {
            'handlers': ['file'],
            'level': 'WARNING',  # Reduce DB query noise in production
            'propagate': False,
        },
        'workerscorner': {
            'handlers': ['file', 'console', 'error_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'celery': {
            'handlers': ['celery_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'apps': {
            'handlers': ['file', 'console', 'error_file'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# ── REST Framework ─────────────────────────────────────────────────────

# Production renderer (no browsable API)
REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'] = [
    'rest_framework.renderers.JSONRenderer',
]

# Throttling
REST_FRAMEWORK['DEFAULT_THROTTLE_CLASSES'] = [
    'rest_framework.throttling.AnonRateThrottle',
    'rest_framework.throttling.UserRateThrottle',
]
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {
    'anon': '100/hour',
    'user': '1000/hour',
    'login': '10/minute',
}

# ── Static Files ───────────────────────────────────────────────────────

# In production, static files served via CDN or reverse proxy
STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.ManifestStaticFilesStorage'

# ── Media Files ────────────────────────────────────────────────────────

# AWS S3 recommended for production media storage
DEFAULT_FILE_STORAGE = 'storages.backends.s3boto3.S3Boto3Storage'

# ── Email ──────────────────────────────────────────────────────────────

# Production email backend (configure with your provider)
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.sendgrid.net')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', 'apikey')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'noreply@workerscorner.com')

# ── Performance ────────────────────────────────────────────────────────

# Connection persistence
DATABASES['default']['CONN_MAX_AGE'] = 60

# Template caching (if templates are used)
TEMPLATES[0]['OPTIONS']['loaders'] = [
    ('django.template.loaders.cached.Loader', [
        'django.template.loaders.filesystem.Loader',
        'django.template.loaders.app_directories.Loader',
    ]),
]

# ── Error Reporting ────────────────────────────────────────────────────

ADMINS = [
    ('WorkersCorner Admin', os.getenv('ADMIN_EMAIL', 'admin@workerscorner.com')),
]

MANAGERS = ADMINS

# Sentry (optional - configure if you have a DSN)
SENTRY_DSN = os.getenv('SENTRY_DSN', '')
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.redis import RedisIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            RedisIntegration(),
        ],
        traces_sample_rate=0.1,
        profiles_sample_rate=0.1,
        send_default_pii=False,
    )
