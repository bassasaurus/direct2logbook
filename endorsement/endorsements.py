"""Compatibility exports; implementation lives in forms, documents, and signing_service."""
from .documents import (
    TEMPLATE_VERSION,
    RESPONSIBILITY,
    CONSENT_VERSION,
    CONSENT,
    consent_for,
    digest,
    endorsement_text,
)
from .forms import (
    EndorsementForm,
    capture_request_digest,
)
from .signing_service import (
    sign_endorsement,
    _sign_endorsement,
    update_reminder,
    reset_corrected_reminder,
)

__all__ = [
    'TEMPLATE_VERSION',
    'RESPONSIBILITY',
    'CONSENT_VERSION',
    'CONSENT',
    'consent_for',
    'digest',
    'endorsement_text',
    'EndorsementForm',
    'capture_request_digest',
    'sign_endorsement',
    '_sign_endorsement',
    'update_reminder',
    'reset_corrected_reminder',
]
