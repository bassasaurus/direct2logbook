import os
from os.path import abspath, dirname
from logbook.monitoring import configure_sentry
from decouple import config, Csv
from botocore.client import Config
import dj_database_url

DEBUG = config('DEBUG', default=False, cast=bool)

print('Dev settings = ', config('DEBUG'))


# The fallback keeps existing production reporting working during deployment.
SENTRY_DSN = config('SENTRY_DSN', default='https://65a9a45f86104c29873f4bdbfa6846b9@sentry.io/5178641')
SENTRY_ENVIRONMENT = config('SENTRY_ENVIRONMENT', default='production' if not DEBUG else 'development')
configure_sentry(debug=DEBUG, dsn=SENTRY_DSN, environment=SENTRY_ENVIRONMENT)
if DEBUG:
    print('Sentry Not Active')


if DEBUG is False:
    STRIPE_SECRET_KEY = config('STRIPE_LIVE_SECRET_KEY')
    STRIPE_TRIAL_PLAN = config('STRIPE_TRIAL_PLAN_LIVE')
    STRIPE_PUBLISHABLE_KEY = config('STRIPE_LIVE_PUBLISHABLE_KEY')
    ENDPOINT_SECRET_KEY = config('ENDPOINT_LIVE_SECRET')
    PLAN_MONTHLY = config('PLAN_MONTHLY_LIVE')
    PLAN_YEARLY = config('PLAN_YEARLY_LIVE')
else:
    STRIPE_SECRET_KEY = config('STRIPE_TEST_SECRET_KEY')
    STRIPE_TRIAL_PLAN = config('STRIPE_TRIAL_PLAN_TEST')
    STRIPE_PUBLISHABLE_KEY = config('STRIPE_TEST_PUBLISHABLE_KEY')
    ENDPOINT_SECRET_KEY = config('ENDPOINT_TEST_SECRET')
    PLAN_MONTHLY = config('PLAN_MONTHLY_TEST')
    PLAN_YEARLY = config('PLAN_YEARLY_TEST')

    print('Stripe Test Keys')

# Build paths inside the project like this: os.path.join(BASE_DIR, ...)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DJANGO_ROOT = dirname(dirname(abspath(__file__)))


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/1.10/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!


SECRET_KEY = config('SECRET_KEY')

# Independent keys: first encrypts, remaining keys permit rotation of old records.
SIGNATURE_ENCRYPTION_KEYS = config('SIGNATURE_ENCRYPTION_KEYS', default='', cast=Csv())
SIGNATURE_ENCRYPTION_KEY_FILE = config('SIGNATURE_ENCRYPTION_KEY_FILE', default='')

# Activate only after mobile push credentials and signed builds are ready.
TRAINING_PUSH_ENABLED = config('TRAINING_PUSH_ENABLED', default=False, cast=bool)
APP_UPDATE_PUSH_ENABLED = config('APP_UPDATE_PUSH_ENABLED', default=TRAINING_PUSH_ENABLED, cast=bool)
EXPO_PUSH_ACCESS_TOKEN = config('EXPO_PUSH_ACCESS_TOKEN', default='')

SITE_ID = 8

# SECURITY WARNING: don't run with debug turned on in production!

ALLOWED_HOSTS = config('ALLOWED_HOSTS', cast=Csv())
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', cast=Csv())
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
# Production is reachable through Nginx -> Gunicorn's private Unix socket.
# Nginx appends its peer to X-Forwarded-For; trust only that rightmost entry.
ALLAUTH_TRUSTED_PROXY_COUNT = config(
    'ALLAUTH_TRUSTED_PROXY_COUNT', default=0 if DEBUG else 1, cast=int,
)
# Identify the site to external map tiles without sharing page paths.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
# Deployment-specific ceilings may be lower than the tested application limits.
CSV_IMPORT_MAX_ROWS = config('CSV_IMPORT_MAX_ROWS', default=10_000, cast=int)
CSV_IMPORT_MAX_BYTES = config('CSV_IMPORT_MAX_BYTES', default=20 * 1024 * 1024, cast=int)
REGISTRY_LOOKUP_PRIMARY = config('REGISTRY_LOOKUP_PRIMARY', default='openairdocs')

CSRF_USE_SESSIONS = True
CSRF_FAILURE_VIEW = 'accounts.security.csrf_failure'
SESSION_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
# Start with a short production policy; increase through the environment after
# validating HTTPS. Subdomains and preload require their own reviewed rollout.
SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=0 if DEBUG else 300, cast=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
CSRF_COOKIE_DOMAIN = config('CSRF_COOKIE_DOMAIN')

APPEND_SLASH = True

# Application definition

INSTALLED_APPS = [
    # autocomplete
    'dal',
    'dal_select2',

    'django.contrib.contenttypes',
    'django.contrib.auth',
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.facebook',
    'allauth.socialaccount.providers.apple',
    'allauth.socialaccount.providers.google',
    'django.contrib.sessions',
    'django.contrib.sites',
    'django.contrib.admin',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # apps
    'api',
    'operations',
    'errors',
    'profile',
    'accounts',
    'impersonate',
    'flights',
    'pdf_output',
    'csv_app',
    'registry_lookup',
    'endorsement.apps.EndorsementConfig',
    'signature_pad',

    'rest_framework',
    'rest_framework.authtoken',
    'django_recaptcha',
    'django_extensions',

    'picklefield',
    'widget_tweaks',
    'columns',
    'extra_views',
    'anymail',
    'storages',
    'django_celery_results',
    'django_celery_beat',

    'payments',
]

AUTHENTICATION_BACKENDS = (
    # Needed to login by username in Django admin, regardless of `allauth`
    'django.contrib.auth.backends.ModelBackend',
    # needed for all_auth
    'allauth.account.auth_backends.AuthenticationBackend',
)


ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*', 'password2*']
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 1
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_CONFIRM_EMAIL_ON_GET = True
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_USER_DISPLAY = 'utils.allauth.user_display'

ACCOUNT_RATE_LIMITS = {
    "login_user": "5/m",      # 5 logins per minute per user
    "login_ip": "20/m",       # 20 logins per minute per IP
    "signup": "5/h/ip",       # 5 signup attempts per hour per IP
}

ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_ADAPTER = 'accounts.adapters.AccountAdapter'
ACCOUNT_USERNAME_BLACKLIST = ['admin', 'pigarkle', 'test']

ACCOUNT_FORMS = {
    'signup': 'accounts.forms.CustomSignupForm',
}


SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_AUTO_SIGNUP = False
SOCIALACCOUNT_FORMS = {'signup': 'accounts.forms.SocialProviderSignupForm'}
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_PROVIDERS = {
    'apple': {},
    'facebook': {
        'METHOD': 'oauth2',
        'SCOPE': ['email', 'public_profile'],
        'FIELDS': ['id', 'email', 'first_name', 'last_name', 'name'],
    },
    'google': {
        'SCOPE': ['profile', 'email'],
        'OAUTH_PKCE_ENABLED': True,
    },
}

LOGIN_REDIRECT_URL = '/home/'
ACCOUNT_LOGOUT_REDIRECT_URL = '/'

ACCOUNT_EMAIL_CONFIRMATION_ANONYMOUS_REDIRECT_URL = ACCOUNT_LOGOUT_REDIRECT_URL
ACCOUNT_EMAIL_CONFIRMATION_AUTHENTICATED_REDIRECT_URL = LOGIN_REDIRECT_URL

# SOCIALACCOUNT_EMAIL_VERIFICATION = ACCOUNT_EMAIL_VERIFICATION
# SOCIALACCOUNT_EMAIL_REQUIRED = ACCOUNT_EMAIL_REQUIRED


MIDDLEWARE = [
    'logbook.db_errors.FriendlyDatabaseErrorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'flights.local_dates.FlightDateTimezoneMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'accounts.support_access.SupportAccessMiddleware',
    'accounts.activity.AccountActivityMiddleware',
    'accounts.early_access.EarlyAccessReadOnlyMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


ROOT_URLCONF = 'logbook.urls'


TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],

        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                # needed for {% media url %}
                'django.template.context_processors.media',
                # needed for allauth
                'django.template.context_processors.request',
            ],
        },
    },
]

MESSAGE_STORAGE = 'django.contrib.messages.storage.cookie.CookieStorage'


INTERNAL_IPS = '127.0.0.1:8000'

WSGI_APPLICATION = 'logbook.wsgi.application'

# Database configuration
# Works with local development, production, and Docker.

DATABASES = {
    'default': dj_database_url.parse(
        config('DATABASE_URL'),
        conn_max_age=0,
    )
}

CONN_MAX_AGE = None


# Password validation
# https://docs.djangoproject.com/en/1.10/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/1.10/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_L10N = False

USE_TZ = True

FORMAT_MODULE_PATH = ['logbook.formats']
DATE_FORMAT = 'M j, Y'
SHORT_DATE_FORMAT = DATE_FORMAT

DATE_INPUT_FORMATS = ['%b %d, %Y', '%B %d, %Y', '%m/%d/%Y', '%Y-%m-%d', '%m-%d-%Y']

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/1.10/howto/static-files/

STATICFILES_FINDERS = [
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
]

STATIC_ROOT = "/home/blakepowell/static"
STATIC_URL = '/static/'
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, "static"),
]


MEDIA_URL = config('MEDIA_URL')

# --- credentials & bucket (env is best; shown here for clarity) ---
AWS_ACCESS_KEY_ID = config("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = config("AWS_SECRET_ACCESS_KEY")
# e.g., "direct2logbook-media"
AWS_STORAGE_BUCKET_NAME = config("AWS_STORAGE_BUCKET_NAME")
# <- MUST MATCH BUCKET'S REAL REGION
AWS_S3_REGION_NAME = config("AWS_S3_REGION_NAME", default="us-east-1")
AWS_S3_SIGNATURE_VERSION = "s3v4"
AWS_S3_ADDRESSING_STYLE = "virtual"   # virtual-hosted-style URLs

# DO NOT set AWS_S3_CUSTOM_DOMAIN when using presigned S3 URLs.
# Leave querystring_auth at default (True) for private objects.

STORAGES = {
    "default": {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": AWS_STORAGE_BUCKET_NAME,
            "region_name": AWS_S3_REGION_NAME,
            # Pin the endpoint to the region so the host & signature match:
            "endpoint_url": f"https://s3.{AWS_S3_REGION_NAME}.amazonaws.com",
            # No access_key/secret_key here; django-storages reads globals above.
            "file_overwrite": False,
            "default_acl": None,
        },
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        # Deployment uses umask 077; Nginx still needs to traverse public asset directories.
        "OPTIONS": {"directory_permissions_mode": 0o755},
    },
}


CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'cache_table',
    }
}


if DEBUG is False:
    LOGGING = {
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'verbose': {
                'format': '[{asctime}] {levelname} {name}: {message}',
                'style': '{',
            },
            'simple': {
                'format': '{levelname}: {message}',
                'style': '{',
            },
        },
        'handlers': {
            'file': {
                'level': 'WARNING',
                'class': 'logging.FileHandler',
                'filename': '/home/blakepowell/logs/django.log',
                'formatter': 'verbose',
            },
        },
        'loggers': {
            'django': {
                'handlers': ['file'],
                'level': 'WARNING',
                'propagate': True,
            },
            'django.request': {
                'handlers': ['file'],
                'level': 'WARNING',
                'propagate': False,
            },
            'django.security.csrf': {
                'handlers': ['file'],
                'level': 'WARNING',
                'propagate': False,
            },
        },
    }


ANYMAIL = {
    "MAILGUN_API_KEY": config('MAILGUN_API_KEY'),
    "MAILGUN_SENDER_DOMAIN": 'mg.direct2logbook.com',
    "MAILGUN_API_URL": config('MAILGUN_API_URL')
}

# if DEBUG is True:
#     EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
# else:
#     EMAIL_BACKEND = "anymail.backends.mailgun.EmailBackend"

EMAIL_BACKEND = "anymail.backends.mailgun.EmailBackend"

DEFAULT_FROM_EMAIL = "no-reply@direct2logbook.com"

# Enable in production with STRIPE_WEBHOOK_ALERT_EMAIL=admin@direct2logbook.com.
# Sending is done by the scheduled check_stripe_webhooks command, never in a request.
STRIPE_WEBHOOK_ALERT_EMAIL = config('STRIPE_WEBHOOK_ALERT_EMAIL', default='')

CSP_IMG_SRC = ("'self'", "data:", "https:", "blob:")

SILENCED_SYSTEM_CHECKS = ['django_recaptcha.recaptcha_test_key_error']

REST_FRAMEWORK = {
    'EXCEPTION_HANDLER': 'logbook.db_errors.exception_handler',
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'api.authentication.DeviceTokenAuthentication',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 100,
    'DATE_FORMAT': '%m/%d/%Y',
    'DATE_INPUT_FORMATS': ['%m/%d/%Y']
}

# fix 3.2 upgrade error
DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

# --- Local development overrides ---
if config('DEBUG', default=False, cast=bool):
    # Don't force HTTPS locally
    SECURE_SSL_REDIRECT = False
    SECURE_HSTS_SECONDS = 0
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False

    # Allow cookies and CSRF over plain HTTP
    CSRF_COOKIE_SECURE = False
    SESSION_COOKIE_SECURE = False

    # Optional: allow local HTTP origins for CSRF
    CSRF_TRUSTED_ORIGINS = [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]

    # Don’t require secure proxy headers in dev
    SECURE_PROXY_SSL_HEADER = None


# Preserve the worker/broker settings formerly in logbook.celery_config.
CELERY_BROKER_URL = config('BROKER_URL')
CELERY_BROKER_POOL_LIMIT = 1
CELERY_BROKER_HEARTBEAT = None
CELERY_BROKER_CONNECTION_TIMEOUT = 30
CELERY_RESULT_BACKEND = 'django-db'
CELERY_EVENT_QUEUE_EXPIRES = 60
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_WORKER_CONCURRENCY = 2
CELERY_WORKER_MAX_TASKS_PER_CHILD = 20


# Off-server PostgreSQL backups via an encrypted rclone Google Drive remote.
DB_BACKUP_REMOTE = config('DB_BACKUP_REMOTE', default='')
DB_BACKUP_RCLONE_CONFIG = config('DB_BACKUP_RCLONE_CONFIG', default='')
DB_BACKUP_STATE_DIR = config('DB_BACKUP_STATE_DIR', default='')
DB_BACKUP_ALERT_EMAIL = config('DB_BACKUP_ALERT_EMAIL', default='')


# Root filesystem alerting reuses the existing backup recipient/private state location.
DISK_ALERT_EMAIL = config('DISK_ALERT_EMAIL', default=DB_BACKUP_ALERT_EMAIL)
DISK_ALERT_STATE_DIR = config('DISK_ALERT_STATE_DIR',
    default=os.path.join(DB_BACKUP_STATE_DIR, 'disk-monitor') if DB_BACKUP_STATE_DIR else '')

# Explicitly enable production background-job alerts; no default recipient locally.
BACKGROUND_JOB_ALERT_EMAIL = config('BACKGROUND_JOB_ALERT_EMAIL', default='')

# Monthly airport-reference refresh writes reports outside the Git checkout.
AIRPORT_SYNC_REPORT_DIR = config(
    'AIRPORT_SYNC_REPORT_DIR', default=os.path.join(os.path.dirname(BASE_DIR), 'logs', 'airport-sync'))



# Existing production log/lock directory; restored local databases cannot run maintenance.
APP_TASK_LOG_DIR = config('APP_TASK_LOG_DIR', default='/home/blakepowell/logs')

# Support access: custom start/stop endpoints enforce CSRF, reason and audit.
IMPERSONATE = {
    'REQUIRE_SUPERUSER': True,
    'ALLOW_SUPERUSER': False,
    'READ_ONLY': True,
    'MAX_DURATION': 15 * 60,
    'CUSTOM_USER_QUERYSET': 'accounts.support_access.targets',
    'REDIRECT_URL': '/home/',
    # Our audit records reason, expiry and non-explicit termination as well.
    # Avoid the package log's storage of raw Django session keys.
    'DISABLE_LOGGING': True,
}
