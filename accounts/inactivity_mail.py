"""Inactivity notices contain account links, never Admin or credential links."""
from django.core.mail import send_mail
from django.urls import reverse
from django.utils.html import escape
from zoneinfo import ZoneInfo

from flights.local_dates import valid_zone


def send_notice(user, state, stage, deadline):
    day = deadline.astimezone(ZoneInfo(valid_zone(state.timezone_name)))
    when = f'midnight (12:00 AM) at the start of {day:%B %d, %Y} ({state.timezone_name})'
    login = 'https://direct2logbook.com' + reverse('account_login')
    greeting = f'Hi {user.first_name or "there"},'
    titles = {
        'initial': 'Your Direct2Logbook Account Is Scheduled for Deletion',
        'reminder': '7 Days Until Your Direct2Logbook Account Is Deleted',
        'final': 'Final Notice: Your Direct2Logbook Account Is Scheduled for Deletion',
    }
    intro = ('Your Direct2Logbook account has been inactive for one year and has no recorded flights, flight-time balances, or signed training records. '
             'You have at least 30 days to keep your account.' if stage == 'initial' else
             'This is a reminder about your inactive Direct2Logbook account.')
    paragraphs = [greeting, intro, f'Your account is scheduled for deletion at {when}.',
                  'Sign in before that time to keep your account and cancel the scheduled deletion.']
    text = '\n\n'.join(paragraphs) + f'\n\nKeep My Account: {login}'
    html = ''.join(f'<p>{escape(part)}</p>' for part in paragraphs)
    html += f'<p><a href="{escape(login)}">Keep My Account</a></p>'
    if stage == 'final':
        download = 'https://direct2logbook.com' + reverse('account_information_download')
        explanation = ('You can download the information stored in this empty account before deletion. '
                       'Signing in to download it also cancels the scheduled deletion. '
                       'Once deleted, your account cannot be restored.')
        text += f'\n\n{explanation}\n\nDownload My Information: {download}'
        html += f'<p>{escape(explanation)}</p><p><a href="{escape(download)}">Download My Information</a></p>'
    if send_mail(titles[stage], text, None, [user.email], html_message=html, fail_silently=False) != 1:
        raise RuntimeError('Inactivity notice was not accepted for delivery.')
