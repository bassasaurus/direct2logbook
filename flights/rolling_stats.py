"""Date-sensitive summary fields shared by save signals and daily maintenance."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.db.models.functions import Trim, Upper
from django.utils import timezone

from flights.models import Flight, Imported, AircraftTotal, AllTotal
from flights.aircraft_classification import SUMMARY_CLASSIFICATIONS


# Fixed rolling-day cutoffs, including the cutoff date and as-of date.
# The month/year column labels are aliases for 180/365/730 days, not calendar months.
# YTD alone resets to January 1; future dates are excluded from every window.
WINDOW_DAYS = {'last_30': 30, 'last_60': 60, 'last_90': 90,
               'last_180': 180, 'last_yr': 365, 'last_2yr': 730}
ROLLING_FIELDS = tuple(WINDOW_DAYS) + ('ytd', 'last_flown')
CATEGORY_FILTERS = {'All': Q(), **{
    key: Q(aircraft_type__aircraft_category=category, aircraft_type__aircraft_class=klass)
    for key, (category, klass) in SUMMARY_CLASSIFICATIONS.items()
}}


def normalize_total_category(label):
    category = label.strip().upper()
    category = 'All' if category == 'ALL' else category
    return category if category in CATEGORY_FILTERS else None


def rolling_values(flights, imported, as_of=None):
    as_of = as_of or timezone.localdate()
    bounds = {field: as_of - timedelta(days=days) for field, days in WINDOW_DAYS.items()}
    bounds['ytd'] = date(as_of.year, 1, 1)
    # CSV-imported flights are normal dated Flight rows. Historical Imported
    # snapshots lack individual dates, so their rolling balances cannot be aged.
    values = flights.exclude(simulator=True).aggregate(
        **{field: Sum('duration', filter=Q(date__gte=start, date__lte=as_of))
           for field, start in bounds.items()},
        last_flown=Max('date', filter=Q(date__lte=as_of)),
    )
    historical_last = imported.filter(last_flown__lte=as_of).aggregate(last=Max('last_flown'))['last']
    dates = [value for value in (values['last_flown'], historical_last) if value is not None]
    values['last_flown'] = max(dates) if dates else None
    for field in bounds:
        values[field] = values[field] or Decimal('0.0')
    return values


def assign_rolling_values(summary, flights, imported, as_of=None):
    for field, value in rolling_values(flights, imported, as_of).items():
        setattr(summary, field, value)


def refresh_rolling_stats(as_of=None, user_id=None, dry_run=False, *, stale_only=False):
    as_of = as_of or timezone.localdate()
    stats = AircraftTotal.objects.all()
    totals = AllTotal.objects.all()
    if user_id is not None:
        stats = stats.filter(user_id=user_id)
        totals = totals.filter(user_id=user_id)
    if stale_only:
        stats = stats.filter(Q(rolling_as_of__lt=as_of) | Q(rolling_as_of__isnull=True))
        totals = totals.filter(Q(rolling_as_of__lt=as_of) | Q(rolling_as_of__isnull=True))
    counts = {'stats': 0, 'totals': 0, 'skipped_total_ids': []}
    users = stats.order_by().values_list('user_id', flat=True).union(
        totals.order_by().values_list('user_id', flat=True))
    for owner_id in users.iterator():
        # The CSV import also locks its user first. Lock summaries in a stable
        # order, update only these eight fields, and commit each user separately.
        with transaction.atomic():
            if not dry_run and not get_user_model().objects.select_for_update().filter(pk=owner_id).exists():
                continue
            for model, summaries, label in ((AircraftTotal, stats, 'stats'), (AllTotal, totals, 'totals')):
                owned = summaries.filter(user_id=owner_id).order_by('pk')
                if not dry_run:
                    owned = owned.select_for_update()
                for summary in owned:
                    if isinstance(summary, AircraftTotal):
                        scope = Q(aircraft_type__aircraft_type=summary.aircraft_type)
                    else:
                        category = normalize_total_category(summary.total)
                        if category is None:
                            # Unknown labels have no safe filtering rule. Preserve
                            # their data and report them without blocking other rows.
                            counts['skipped_total_ids'].append(summary.pk)
                            continue
                        scope = CATEGORY_FILTERS[category]
                    values = rolling_values(
                        Flight.objects.filter(user_id=owner_id).filter(scope),
                        Imported.objects.filter(user_id=owner_id).filter(scope), as_of,
                    )
                    if not dry_run:
                        model.objects.filter(pk=summary.pk).update(**values, rolling_as_of=as_of)
                    counts[label] += 1
    return counts


def supported_totals(queryset):
    # Preserve unsupported historical rows without repeatedly attempting them.
    return queryset.annotate(_rolling_category=Upper(Trim('total'))).filter(
        _rolling_category__in=[category.upper() for category in CATEGORY_FILTERS])


def ensure_current_rolling_stats(user, as_of=None):
    """Catch up only this owner's stale derived windows when daily cron is late."""
    as_of = as_of or timezone.localdate()
    stale = Q(rolling_as_of__lt=as_of) | Q(rolling_as_of__isnull=True)
    stats = AircraftTotal.objects.filter(user=user).filter(stale).order_by().values_list('pk')
    totals = supported_totals(AllTotal.objects.filter(user=user)).filter(stale).order_by().values_list('pk')
    if not stats.union(totals).exists():
        return {'stats': 0, 'totals': 0, 'skipped_total_ids': []}
    # The worker and requests lock the same user before rereading stale rows.
    # A second request waits, then sees the first transaction's completed stamp.
    return refresh_rolling_stats(as_of, user_id=user.pk, stale_only=True)
