"""Import-only PIC/SIC history. Existing role data always takes precedence."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .dates import interpret_dates
from .validation import CSVValidationError

ROLE_FIELDS = ('pilot in command', 'second in command', 'solo', 'dual', 'instructor')


def has_role(value):
    value = value.strip().lower()
    if value in ('', 'false', 'no'):
        return False
    try:
        return Decimal(value) != 0
    except InvalidOperation:
        return True  # Malformed source roles must be reviewed, never overwritten.


def apply_history(content, history, source_errors=None):
    ranges = history.get('ranges')
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 50:
        raise CSVValidationError('Add between 1 and 50 role periods.')
    interpreted, order = interpret_dates(content, history.get('date_order', 'auto'))
    records = list(csv.reader(io.StringIO(interpreted)))
    header = records[0]
    dated = [(line, row, date.fromisoformat(row[0])) for line, row in enumerate(records[1:], 2) if any(cell.strip() for cell in row)]
    if not dated:
        raise CSVValidationError('No dated flights were found.')
    first, last = min(item[2] for item in dated), max(item[2] for item in dated)
    explicit_ends = any(isinstance(item, dict) and 'end' in item for item in ranges)
    if explicit_ends and not all(isinstance(item, dict) and 'end' in item for item in ranges):
        raise CSVValidationError('Set a To date or End of File for every role period.')
    periods, starts = [], set()
    for item in ranges:
        if not isinstance(item, dict) or item.get('role') not in ('pic', 'sic'):
            raise CSVValidationError('Choose PIC or SIC for each period.')
        start_value = item.get('start', '')
        if not isinstance(start_value, str):
            raise CSVValidationError('Enter a valid start date for each period.')
        try:
            start = date.fromisoformat(start_value) if start_value else first
        except (ValueError, TypeError):
            raise CSVValidationError('Enter a valid start date for each period.') from None
        if start in starts:
            raise CSVValidationError('Role periods cannot have the same start date.')
        if start > last:
            raise CSVValidationError('A role period starts after the last flight in the file.')
        starts.add(start)
        end = None
        if explicit_ends:
            end_value = item['end']
            if not isinstance(end_value, str):
                raise CSVValidationError('Enter a valid To date or select End of File.')
            try:
                end = date.fromisoformat(end_value) - timedelta(days=1) if end_value else last
            except (ValueError, TypeError, OverflowError):
                raise CSVValidationError('Enter a valid To date or select End of File.') from None
            if end < start:
                raise CSVValidationError('To must be after From. The To date begins the next role.')
        periods.append({'start': start, 'end': end, 'role': item['role'], 'flights': 0, 'assigned': 0, 'preserved': 0, 'flagged': 0})
    periods.sort(key=lambda item: item['start'])
    if periods[0]['start'] > first:
        raise CSVValidationError(f'Add an earlier role period covering {first.isoformat()}, or select Beginning of File.')
    for index, period in enumerate(periods):
        expected_end = periods[index + 1]['start'] - timedelta(days=1) if index + 1 < len(periods) else last
        if explicit_ends and period['end'] != expected_end:
            raise CSVValidationError('Role periods must meet at the same boundary date and cover through End of File, without gaps or overlaps.')
        period['end'] = expected_end
    role_indexes = [header.index(name) for name in ROLE_FIELDS]
    for line, row, when in dated:
        period = next(item for item in reversed(periods) if item['start'] <= when)
        period['flights'] += 1
        if (source_errors or {}).get(str(line)):
            period['flagged'] += 1
        elif any(has_role(row[index]) for index in role_indexes):
            period['preserved'] += 1
        elif has_role(row[header.index('simulator')]):
            period['preserved'] += 1  # Never assign aircraft PIC/SIC to device time.
        else:
            try:
                duration = Decimal(row[header.index('duration')])
                valid_duration = duration.is_finite() and duration > 0
            except InvalidOperation:
                valid_duration = False
            if not valid_duration:
                period['flagged'] += 1
                continue
            target = 'pilot in command' if period['role'] == 'pic' else 'second in command'
            row[header.index(target)] = row[header.index('duration')]
            period['assigned'] += 1
    output = io.StringIO()
    csv.writer(output).writerows(records)
    preview = [{**item, 'start': item['start'].isoformat(), 'end': item['end'].isoformat()} for item in periods]
    return output.getvalue(), preview, order
