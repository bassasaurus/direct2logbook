"""Sentry error reporting shared by Django and Celery startup."""
import sentry_sdk
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.django import DjangoIntegration


def configure_sentry(*, debug, dsn, environment):
    if debug or not dsn:
        return None
    return sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        # Preserve the application's existing error-reporting data policy.
        send_default_pii=True,
        traces_sample_rate=0.0,
        profiles_sample_rate=0.0,
        enable_logs=False,
        before_send=redact_signing_event,
    )


def redact_signing_event(event, hint=None):
    """Keep instructor bearer links, codes and drawings out of diagnostics."""
    import re
    pattern = re.compile(r'(/training/sign/)([^/\s?#]+)')
    url = event.get('request', {}).get('url', '')
    matches = pattern.findall(url)
    signing = bool(matches) or '/api/mobile/auth/' in url
    tokens = [token for _, token in matches]
    def scrub(value):
        if isinstance(value, str):
            value = pattern.sub(r'\1[redacted]', value)
            for token in tokens:
                value = value.replace(token, '[redacted]')
            return value
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, dict):
            return {key: '[redacted]' if key.lower() in {'verification_code','code_hash','strokes','encrypted_data','token_digest',
                'identity_token','id_token','authorization_code','nonce','nonce_digest',
                'instructor_certificate_number','pilot_certificate_number','instructor_certificate','pilot_certificate',
                'medical_issue_date','medical_warning_dismissed_for','web_reminder_preferences','first_class','second_class','third_class','over_40'} or signing and key in {'vars','data','cookies','headers','query_string'} else scrub(item)
                    for key,item in value.items()}
        return value
    return scrub(event)
