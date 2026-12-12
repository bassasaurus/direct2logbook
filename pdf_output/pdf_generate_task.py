"""PDF task orchestration; data preparation and page rendering are separate."""
import logging
import os
import sys
import platform
import inspect
import hashlib
import uuid
import boto3
import botocore
from email.utils import make_msgid
from celery.exceptions import Retry, SoftTimeLimitExceeded
from botocore.exceptions import ClientError, ConnectionClosedError, EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError
from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.core.mail import EmailMessage
from django.db import OperationalError as DatabaseOperationalError
from django.db.models import F
from django.utils import timezone
from profile.models import Profile
from logbook.celery import app
from .models import PDFRequest
from .export_data import prepare_export, signature_storage_key as _derive_storage_key_from_signature
from .rendering import render_pdf, PageWidthTable

logger = logging.getLogger(__name__)

def _func_fingerprint(func):
    try:
        src = inspect.getsource(func)
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        src = repr(func)
    h = hashlib.sha256(src.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return h


def _celery_env_report():
    from django.conf import settings as dj
    try:
        boto_ver = boto3.__version__
        botocore_ver = botocore.__version__
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        boto_ver = botocore_ver = "?"
    try:
        from django.core.files.storage import default_storage as ds
        storage_cls = f"{ds.__class__.__module__}.{ds.__class__.__name__}"
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        storage_cls = "<unknown>"
    return {
        "py": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE"),
        "AWS_BUCKET": getattr(dj, "AWS_STORAGE_BUCKET_NAME", None),
        "AWS_REGION": getattr(dj, "AWS_S3_REGION_NAME", None),
        "AWS_SIG": getattr(dj, "AWS_S3_SIGNATURE_VERSION", None),
        "DEBUG": getattr(dj, "DEBUG", None),
        "boto3": boto_ver,
        "botocore": botocore_ver,
        "storage": storage_cls,
    }



def _build_pdf(user, *, sample=False, include_training=False, sections=None, layout='standard'):
    logger.info('pdf_generate: START user=%s env=%s fp=%s',
                user.pk, _celery_env_report(), _func_fingerprint(render_pdf))
    return render_pdf(prepare_export(user, sample=sample, include_training=include_training,
                                     sections=sections, layout=layout))


def _retryable_render_error(exc):
    if isinstance(exc, (ConnectionError, TimeoutError, DatabaseOperationalError,
                        ConnectionClosedError, EndpointConnectionError,
                        ConnectTimeoutError, ReadTimeoutError)):
        return True
    if isinstance(exc, ClientError):
        code = exc.response.get('Error', {}).get('Code')
        status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode', 0)
        return status in (429, 500, 502, 503, 504) or code in (
            'SlowDown', 'Throttling', 'ThrottlingException', 'RequestTimeout',
        )
    return False


@app.task(bind=True, ignore_result=True, max_retries=2,
          soft_time_limit=600, time_limit=660)
def pdf_generate(self, user_pk, request_id=None):
    # Older queued messages contain only user_pk; create a receipt for them too.
    if request_id is None:
        job, _ = PDFRequest.objects.get_or_create(
            task_id=self.request.id or str(uuid.uuid4()), defaults={'user_id': user_pk},
        )
    else:
        job = PDFRequest.objects.get(pk=request_id)
    if job.user_id != user_pk:
        raise ValueError('PDF request owner mismatch')
    retry_number = self.request.retries
    claimed = PDFRequest.objects.filter(
        pk=job.pk, render_attempts=retry_number,
        status__in=[PDFRequest.Status.QUEUED, PDFRequest.Status.UNCONFIRMED,
                    PDFRequest.Status.RETRYING],
    ).update(status=PDFRequest.Status.PROCESSING,
             render_attempts=F('render_attempts') + 1, updated_at=timezone.now())
    if not claimed:
        return  # Duplicate delivery must not render or send again.

    sending = False
    rendering_complete = False
    try:
        user = User.objects.get(pk=user_pk)
        render_options = {'sections': job.sections} if job.sections is not None else {}
        if job.layout != 'standard':
            render_options['layout'] = job.layout
        pdf_bytes = _build_pdf(user, **render_options)
        rendering_complete = True
        email = EmailMessage(
            f'Logbook for {user.first_name} {user.last_name}',
            'Good luck on your interview!', 'noreply@direct2logbook.com',
            [user.email], reply_to=['noreply@direct2logbook.com'],
            headers={'Message-ID': make_msgid(idstring=str(job.pk), domain='direct2logbook.com')},
        )
        email.attach('Logbook.pdf', pdf_bytes, 'application/pdf')
        allowed_to_send = PDFRequest.objects.filter(
            pk=job.pk, status=PDFRequest.Status.PROCESSING,
            render_attempts=retry_number + 1,
        ).update(status=PDFRequest.Status.SENDING, updated_at=timezone.now())
        if not allowed_to_send:
            # The stale-job monitor closed this attempt while rendering.
            # Never let an old worker send after the user is allowed to retry.
            return
        sending = True
        sent = email.send(fail_silently=False)
        if sent != 1:
            # A zero result confirms this invocation did not submit a message.
            sending = False
            raise RuntimeError('Mail backend did not submit PDF email')
        PDFRequest.objects.filter(
            pk=job.pk, render_attempts=retry_number + 1,
            status__in=[PDFRequest.Status.SENDING, PDFRequest.Status.UNCERTAIN],
        ).update(status=PDFRequest.Status.SENT, updated_at=timezone.now())
    except Exception as exc:
        if (not rendering_complete and not isinstance(exc, SoftTimeLimitExceeded)
                and _retryable_render_error(exc) and retry_number < self.max_retries):
            allowed_to_retry = PDFRequest.objects.filter(
                pk=job.pk, status=PDFRequest.Status.PROCESSING,
                render_attempts=retry_number + 1,
            ).update(status=PDFRequest.Status.RETRYING, updated_at=timezone.now())
            if not allowed_to_retry:
                raise  # Recovery closed this attempt; do not reopen it.
            logger.warning('Retrying PDF rendering request_id=%s attempt=%s',
                           job.pk, retry_number + 1, exc_info=True)
            try:
                raise self.retry(
                    exc=exc, args=(user_pk,), kwargs={'request_id': str(job.pk)},
                    countdown=30 * (2 ** retry_number), retry=False,
                )
            except Retry:
                raise
            except Exception:
                # Publication can be ambiguous. A retry accepted by the broker
                # may already be processing, so never overwrite its newer state.
                PDFRequest.objects.filter(
                    pk=job.pk, status=PDFRequest.Status.RETRYING,
                    render_attempts=retry_number + 1,
                ).update(status=PDFRequest.Status.FAILED, updated_at=timezone.now())
                logger.exception('Could not schedule PDF retry request_id=%s', job.pk)
                raise
        PDFRequest.objects.filter(
            pk=job.pk, render_attempts=retry_number + 1,
            status__in=[PDFRequest.Status.PROCESSING, PDFRequest.Status.SENDING],
        ).update(
            status=PDFRequest.Status.UNCERTAIN if sending else PDFRequest.Status.FAILED,
            updated_at=timezone.now(),
        )
        logger.exception('PDF request failed request_id=%s', job.pk)
        raise
    return None


@app.task(ignore_result=True)
def celery_debug_probe(user_pk):
    # Light-weight probe to ensure the worker has the same env and can open the signature via storage
    info = _celery_env_report()
    details = {"env": info, "user": user_pk}
    try:
        user = User.objects.get(pk=user_pk)
        if Profile.objects.filter(user=user).exists():
            sig = Profile.objects.get(user=user)
            key = _derive_storage_key_from_signature(sig)
            details["sig_key"] = key
            if key:
                with default_storage.open(key, "rb") as fh:
                    chunk = fh.read(16)
                    details["sig_first_bytes_hex"] = chunk.hex()
    except Exception as e:
        details["error"] = str(e)
    logger.info("celery_debug_probe: %s", details)
    return details
