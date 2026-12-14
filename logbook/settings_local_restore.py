"""Local restored database, with opt-in live email and temporary signing URLs."""
import os
from pathlib import Path

from decouple import config
from django.core.exceptions import ImproperlyConfigured
from operations.local_database import local_database_url

# Set these before importing base settings: it must never initialize live Stripe
# or production Sentry, even if the normal .env or shell says DEBUG=False.
os.environ['DEBUG'] = 'True'
os.environ['SENTRY_DSN'] = ''
os.environ['SENTRY_ENVIRONMENT'] = 'local-restore'
os.environ['DATABASE_URL'] = local_database_url(
    config('DATABASE_URL'), config('LOCAL_RESTORE_DATABASE_URL', default='') or None,
)

from .settings import *  # noqa: E402,F403

LOCAL_RESTORE_MODE = True
# Explicit local opt-in only; production and Linux deployments keep their existing key source.
LOCAL_RESTORE_KEYCHAIN_HELPER = config('LOCAL_RESTORE_KEYCHAIN_HELPER', default='')
if LOCAL_RESTORE_KEYCHAIN_HELPER:
    from operations.local_keychain import load_encryption_keys
    SIGNATURE_ENCRYPTION_KEYS = load_encryption_keys(LOCAL_RESTORE_KEYCHAIN_HELPER)
    SIGNATURE_ENCRYPTION_KEY_FILE = ''
if not STRIPE_SECRET_KEY.startswith('sk_test_') or not STRIPE_PUBLISHABLE_KEY.startswith('pk_test_'):
    raise ImproperlyConfigured('Local restore settings require Stripe test secret and publishable keys.')

ENDORSEMENT_PUBLIC_BASE_URL = config('LOCAL_ENDORSEMENT_PUBLIC_URL', default='')
LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS = config('LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS',default=False,cast=bool)
LOCAL_RESTORE_LIVE_EMAIL = config('LOCAL_RESTORE_LIVE_EMAIL', default=False, cast=bool)
if not LOCAL_RESTORE_LIVE_EMAIL:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
    ANYMAIL = {}
EMAIL_HOST = 'localhost'
EMAIL_HOST_USER = ''
EMAIL_HOST_PASSWORD = ''
EMAIL_USE_TLS = False
EMAIL_USE_SSL = False
SENTRY_DSN = ''
SENTRY_ENVIRONMENT = 'local-restore'
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]', '10.0.2.2'] + config(
    'LOCAL_RESTORE_ALLOWED_HOSTS', default='', cast=lambda value: [host.strip() for host in value.split(',') if host.strip()],
)
CSRF_TRUSTED_ORIGINS = config('LOCAL_RESTORE_CSRF_TRUSTED_ORIGINS', default='', cast=lambda value:[item.strip() for item in value.split(',') if item.strip()])
CSRF_COOKIE_DOMAIN = None
SESSION_COOKIE_DOMAIN = None
SESSION_COOKIE_NAME = 'd2l_local_restore_session'
CSRF_COOKIE_NAME = 'd2l_local_restore_csrf'
ALLAUTH_TRUSTED_PROXY_COUNT = 0

# Avoid writing to production media and avoid using copied cache entries at runtime.
MEDIA_ROOT = str(Path.home() / '.local/share/direct2logbook/local-media')
MEDIA_URL = '/media/'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'local-restore'}}

# The local broker and queue cannot consume the production/default task queue.
from kombu import Queue  # noqa: E402
CELERY_BROKER_URL = 'amqp://guest:guest@127.0.0.1:5672//'
CELERY_TASK_DEFAULT_QUEUE = 'd2l-local-restore-' + DATABASES['default']['NAME']
CELERY_TASK_DEFAULT_EXCHANGE = CELERY_TASK_DEFAULT_QUEUE
CELERY_TASK_DEFAULT_ROUTING_KEY = CELERY_TASK_DEFAULT_QUEUE
CELERY_ENDORSEMENT_QUEUE = CELERY_TASK_DEFAULT_QUEUE + '-endorsements'
CELERY_TASK_QUEUES = (
    Queue(CELERY_TASK_DEFAULT_QUEUE, routing_key=CELERY_TASK_DEFAULT_ROUTING_KEY),
    Queue(CELERY_ENDORSEMENT_QUEUE, routing_key=CELERY_ENDORSEMENT_QUEUE),
)
CELERY_TASK_ROUTES = {
    'signature.tasks.deliver_invitation': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.deliver_endorsement': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.deliver_training_notice': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.reconcile_training_account': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.recover_training_requests': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.deliver_correction_requests': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.deliver_lesson_invalidation_warnings': {'queue': CELERY_ENDORSEMENT_QUEUE},
    'signature.tasks.check_endorsement_expiry': {'queue': CELERY_ENDORSEMENT_QUEUE},
}
CELERY_TASK_CREATE_MISSING_QUEUES = False
CELERY_TASK_ALWAYS_EAGER = False
CELERY_BEAT_SCHEDULE = {}
CELERY_BEAT_SCHEDULER = 'celery.beat.PersistentScheduler'

# Monitoring and backup jobs must not act as production jobs from this copy.
DB_BACKUP_REMOTE = ''
DB_BACKUP_ALERT_EMAIL = ''
STRIPE_WEBHOOK_ALERT_EMAIL = ''
DISK_ALERT_EMAIL = ''
BACKGROUND_JOB_ALERT_EMAIL = ''
LOCAL_RESTORE_BACKUP_REMOTE = config('LOCAL_RESTORE_BACKUP_REMOTE', default='d2lbackups:postgresql')
LOCAL_RESTORE_RCLONE_CONFIG = config('LOCAL_RESTORE_RCLONE_CONFIG', default=str(Path.home() / '.config/rclone/d2l-backups.conf'))
LOCAL_RESTORE_STATE_DIR = config('LOCAL_RESTORE_STATE_DIR', default=str(Path.home() / '.local/share/direct2logbook/local-restore'))
