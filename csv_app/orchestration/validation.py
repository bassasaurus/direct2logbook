"""Final preview validation; called under account and batch locks."""
from ..validation import CSVValidationError, CSVPreviewExpired
from ..records import validate_record_snapshot
from ..rows import validate_import_requirements
from ..overlaps import validate_overlap_review, OverlapReviewRequired


def validate_confirmation(batch, user, *, expected_task_id=None):
    if batch.is_expired:
        raise CSVPreviewExpired('This CSV preview has expired. Upload and inspect the file again.')
    if not batch.mapping_complete:
        raise CSVValidationError('Match the columns before importing.')
    if not batch.rows_complete:
        raise CSVValidationError('Correct or exclude invalid rows before importing.')
    if batch.date_order == 'pending':
        raise CSVValidationError('Choose a date format before importing.')
    validate_record_snapshot(batch, user, lock=True)
    validate_import_requirements(batch, user)
    try:
        validate_overlap_review(batch, user)
    except OverlapReviewRequired:
        if expected_task_id is not None:
            raise OverlapReviewRequired('Your logbook changed after review. No entries were imported. Upload the file again to review possible duplicates.') from None
        raise


def validate_resolved_flight(row, values, aircraft, registration, index):
    if values.get('device_type') or values.get('device_id') or values.get('instrument_credit_eligible'):
        from flights.simulator_validation import validate_simulator_entry
        errors = validate_simulator_entry(values, aircraft_category=aircraft.aircraft_category)
        if values.get('cross_country'):
            errors['cross_country'] = 'Select either Sim or Cross-country.'
        if errors:
            raise CSVValidationError(f'Row {index}: {"; ".join(errors.values())}')
    from ..flight_rules import flight_errors
    errors = flight_errors(row, aircraft, registration)
    if errors:
        raise CSVValidationError(f'Row {index}: {"; ".join(errors.values())}')
