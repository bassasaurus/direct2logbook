"""Completion notification, independent of successful flight persistence."""
import logging
from email.utils import make_msgid
from django.core.mail import EmailMessage
logger = logging.getLogger('django.csv_app')


def email_confirmation(request):

    subject = "Your logbook import is complete!"
    body = '''
Your flights have been added to your logbook.

Review your imported flights:
https://direct2logbook.com/flights/logbook/

Thank you for using Direct2Logbook.
'''
    email = EmailMessage(
        subject,
        body,
        'noreply@direct2logbook.com',

        [request.user.email],
        reply_to=['no-reply@direct2logbook.com'],
        headers={'Message-ID': make_msgid(domain='direct2logbook.com')},
    )
    if email.send(fail_silently=False) != 1:
        logger.warning('CSV completion email was not submitted user_id=%s', request.user.pk)


def _notify_import_complete(request):
    try:
        email_confirmation(request)
    except Exception:
        # Imported data stays committed even if notification fails.
        logger.exception('CSV completion email failed user_id=%s', request.user.pk)

