"""Read-only production checks for the incoming flight constraints.

Pipe this target-commit script into the currently deployed Python environment,
before stopping services or changing dependencies/schema. Only IDs are reported.
The queries deliberately do not require newly introduced model fields.
"""
import os


def check_flight_constraints():
    from django.db import connection, transaction
    from django.db.models import F, Q
    from flights.models import Approach, Flight

    issues = []
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
        rows = Flight.objects.all()
        legacy = Q(simulator=True, device_type='', device_id='', atd_type='', instrument_credit_eligible=False)
        metadata = Q(device_type__in=['FFS', 'FTD', 'ATD'], registration__isnull=True) & ~Q(device_id__regex=r'^\s*$') & (
            Q(device_type='ATD', atd_type__in=['BATD', 'AATD']) | Q(device_type__in=['FFS', 'FTD'], atd_type=''))
        actual = ~Q(simulator=True, simulator__isnull=False) & Q(device_type='', device_id='', atd_type='', instrument_credit_eligible=False)
        checks = {
            'Duration outside 0.1–60.0 or missing': rows.filter(Q(duration__isnull=True) | Q(duration__lt=0.1) | Q(duration__gt=60)),
            'Instrument time above Duration': rows.filter(Q(instrument__gt=F('duration')) | Q(simulated_instrument__gt=F('duration'))),
            'Combined aircraft instrument time above Duration': rows.exclude(simulator=True).filter(duration__lt=F('instrument') + F('simulated_instrument')),
            'Nonpositive approach count': Approach.objects.filter(number__lte=0),
            'Incomplete device metadata': rows.exclude(actual | legacy | (Q(simulator=True) & metadata)),
            'Device credit missing Dual/instrument time': rows.filter(instrument_credit_eligible=True).exclude(simulator=True, dual=True, simulated_instrument__isnull=False, simulated_instrument__gt=0),
            'Simulator with XC': rows.filter(simulator=True, cross_country=True),
        }
        for label, query in checks.items():
            count = query.count()
            if count:
                ids = list(query.order_by('pk').values_list('pk', flat=True)[:25])
                issues.append(f'{label}: {count} record(s); IDs {ids}')
    return issues


if __name__ == '__main__':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'logbook.settings')
    import django
    django.setup()
    failures = check_flight_constraints()
    if failures:
        for message in failures:
            print(message)
        raise SystemExit('Production data needs review. Services and schema are unchanged.')
    print('Production flight-constraint preflight passed.')
