"""Transactional import execution and idempotent confirmation."""
from flights.models import Aircraft, TailNumber
from logbook.celery import app
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ..models import CSVImportBatch
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
import logging
from ..validation import parse_csv, CSVValidationError
from ..duplicates import submitted_copy
from flights.summary_batch import batch_flight_summaries

from .notifications import _notify_import_complete
from .validation import validate_confirmation, validate_resolved_flight
from .preview_state import complete_preview
logger = logging.getLogger('django.csv_app')

@app.task(name='csv_app.csv_import.csv_import')
def csv_import(request, file):
    rows, _ = parse_csv(file)  # Parse the whole file before touching flight data.
    user = request.user
    with transaction.atomic():
        # Serialize imports for this user, including existing totals signals.
        get_user_model().objects.select_for_update().get(pk=user.pk)
        with batch_flight_summaries(user):
            _save_flights(user, rows)
        transaction.on_commit(lambda: _notify_import_complete(request))
    return len(rows)


def _save_flights(user, rows):
    for index, row in enumerate(rows, start=2):
        from flights.operating_rules import prepare_flight_rule
        values = prepare_flight_rule(row.copy(), user=user)
        aircraft, _ = Aircraft.objects.get_or_create(user=user, aircraft_type=values.pop('aircraft'))
        registration_name = values.pop('registration')
        registration = None
        if registration_name:
            registration, _ = TailNumber.objects.get_or_create(
                user=user, registration=registration_name, defaults={'aircraft': aircraft})
            if registration.aircraft_id != aircraft.pk:
                raise CSVValidationError(f'Row {index}: registration belongs to a different aircraft type.')
        validate_resolved_flight(row, values, aircraft, registration, index)
        values.pop('approaches')
        details = values.pop('approach_details')
        from flights.saving import create_flight
        try:
            create_flight(user=user, values={**values, 'aircraft_type': aircraft, 'registration': registration},
                approaches=details, validate_model=True)
        except ValidationError as exc:
            raise CSVValidationError(f'Row {index}: {"; ".join(exc.messages)}') from exc


@transaction.atomic
def confirm_csv_import(request, batch_id, expected_task_id=None):
    # Match the import's user-first lock ordering. All duplicate confirmations
    # wait for the original transaction and then read its committed outcome.
    get_user_model().objects.select_for_update().get(pk=request.user.pk)
    try:
        batch = CSVImportBatch.objects.select_for_update().get(pk=batch_id, user=request.user)
    except CSVImportBatch.DoesNotExist:
        raise Http404('Import not found')
    if batch.completed:
        return batch, True
    if expected_task_id is not None and (
        batch.task_id != expected_task_id or batch.status != CSVImportBatch.Status.PROCESSING
    ):
        return batch, True  # A stale/duplicate worker must never reopen this batch.
    previous = submitted_copy(request.user, batch.source_digest, exclude=batch.pk)
    if previous is not None:
        return previous, True
    validate_confirmation(batch, request.user, expected_task_id=expected_task_id)
    from flights.local_dates import flight_date_timezone, current_zone
    with flight_date_timezone(batch.source_metadata.get('validation_timezone', current_zone())):
        count = csv_import(request, batch.content)
    complete_preview(batch, count)
    return batch, False

