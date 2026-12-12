"""Preview state transitions, without HTTP rendering or flight writes."""
from django.utils import timezone
from ..models import CSVImportBatch
from ..rows import stage_rows


def complete_preview(batch, count):
    batch.row_count = count
    batch.completed = True
    batch.completed_at = timezone.now()
    batch.content = ''
    batch.row_data = {}
    batch.status = CSVImportBatch.Status.COMPLETED
    batch.updated_at = timezone.now()
    batch.error_message = ''
    batch.save(update_fields=['row_count', 'completed', 'completed_at', 'content', 'row_data', 'status', 'updated_at', 'error_message'])



def prepare_preview(batch, user, content):
    from ..flight_rules import apply_account_rule_default
    content = apply_account_rule_default(content, user)
    batch.row_data = stage_rows(content)
    excluded_registrations = set(batch.column_mapping.get('aircraft', {}).get('excluded_registrations', []))
    for row in batch.row_data['rows']:
        if row['line'] in batch.source_metadata.get('excluded_source_lines', []) or row['values'][2].strip().upper() in excluded_registrations:
            row['excluded'] = True
            row['exclusion_reason'] = 'Excluded during aircraft type review.'
    if batch.column_mapping.get('_xc_mode', {}).get('value') == 'review':
        for row in batch.row_data['rows']:
            from ..role_history import has_role
            row['needs_xc_review'] = not has_role(row['values'][17]) and not row['values'][7].strip()
    batch.row_data['record_choices'] = batch.source_metadata.get('record_choices', {})
    batch.row_data['role_times'] = batch.source_metadata.get('role_times', False)
    batch.row_data['source_errors'] = batch.source_metadata.get('source_errors', {})
    batch.content = content
    batch.mapping_complete = True
    batch.row_count = len(batch.row_data['rows'])
    return content
