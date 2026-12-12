"""Defer import summaries without disconnecting signals in other requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from types import SimpleNamespace

from django.db import connection

SUMMARY_SECTIONS = frozenset({'aircraft', 'categories', 'weight', 'rules', 'power', 'attributes'})


@dataclass
class SummaryBatch:
    user_id: int
    aircraft_ids: set = field(default_factory=set)
    sections: set = field(default_factory=set)
    categories: set = field(default_factory=set)


_current_batch = ContextVar('flight_summary_batch', default=None)


def defer_flight_summary(instance, *, sections=None, categories=None):
    from flights.models import Flight
    batch = _current_batch.get()
    if batch is None or not isinstance(instance, Flight) or instance.user_id != batch.user_id:
        return False
    batch.aircraft_ids.add(instance.aircraft_type_id)
    batch.sections.update(SUMMARY_SECTIONS if sections is None else sections)
    if categories is None:
        from .aircraft_classification import summary_key
        from .models import Aircraft
        batch.categories.add('All')
        batch.categories.update(summary_key(row.aircraft_category, row.aircraft_class)
            for row in Aircraft.objects.filter(pk=instance.aircraft_type_id, user_id=instance.user_id))
    else:
        batch.categories.update(categories)
    batch.categories.discard(None)
    previous = getattr(instance, '_previous_summary_aircraft_id', None)
    if previous:
        batch.aircraft_ids.add(previous)
    return True


@contextmanager
def batch_flight_summaries(user):
    """Finish summaries before the caller's transaction commits; failures roll back."""
    if not connection.in_atomic_block:
        raise RuntimeError('Summary batching requires an atomic transaction.')
    parent = _current_batch.get()
    if parent is not None:
        if parent.user_id != user.pk:
            raise RuntimeError('A summary batch must belong to one account.')
        yield
        return
    batch = SummaryBatch(user.pk)
    token = _current_batch.set(batch)
    try:
        yield
    finally:
        # Exceptions skip the rebuild, but always restore ordinary signal behavior.
        _current_batch.reset(token)
    if batch.aircraft_ids:
        rebuild_flight_summaries(user, batch.aircraft_ids, sections=batch.sections, categories=batch.categories)


def rebuild_flight_summaries(user, aircraft_ids, *, sections=None, categories=None):
    from flights.aircraft_classification import summary_key
    from flights.models import Aircraft, AllTotal
    from flights.signal_stat import prune_orphan_aircraft_totals, stat_update
    from flights.signal_total import total_all_update
    from flights.signal_extra import weight_update, regs_update, power_update, endorsement_update

    aircraft = list(Aircraft.objects.filter(user=user, pk__in=aircraft_ids).order_by('pk'))
    sections = SUMMARY_SECTIONS if sections is None else sections
    # Each affected category is rebuilt once, after all batch rows are saved.
    keys = ({'All'} | {summary_key(item.aircraft_category, item.aircraft_class) for item in aircraft}
            if categories is None else set(categories))
    instance = SimpleNamespace(user=user, user_id=user.pk, aircraft_type=aircraft[0] if aircraft else None)
    if 'categories' in sections:
        if categories is None:
            # Explicit maintenance rebuilds retain their full-account repair
            # behavior; automatic source changes always supply affected keys.
            for key in sorted(keys - {None, ''}):
                AllTotal.objects.get_or_create(user=user, total=key)
        total_all_update(None, instance, categories=None if categories is None else keys)
    if 'aircraft' in sections:
        prune_orphan_aircraft_totals(user)
        for item in aircraft:
            stat_update(None, SimpleNamespace(user=user, user_id=user.pk, aircraft_type=item))
    if 'weight' in sections:
        weight_update(None, instance)
    if 'rules' in sections:
        regs_update(None, instance, using=connection.alias)
    if 'power' in sections:
        power_update(None, instance)
    if 'attributes' in sections:
        endorsement_update(None, instance)
