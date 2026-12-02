from flights.queryset_helpers import is_user_deletion
from flights.models import Flight, TailNumber, Aircraft, Imported, AircraftAttributeTotal, Regs, Power, Weight
from django.db.models.signals import post_save, post_delete
from django.db import transaction
from django.db.models import Q, Sum
from django.dispatch import receiver
from flights.summary_batch import defer_flight_summary


@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Flight)
@receiver(post_save, sender=Aircraft)
@receiver(post_delete, sender=Aircraft)
@receiver(post_save, sender=Imported)
@receiver(post_delete, sender=Imported)
def weight_update(sender, instance, dispatch_uid="weight_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    flight = Flight.objects.filter(user=instance.user).exclude(simulator=True)
    imported = Imported.objects.filter(user=instance.user)
    from flights.summary_values import attribute_values
    fields = {'Small': 'small', 'Large': 'large', 'Heavy': 'heavy', 'Super': 'superr'}
    conditions = {label: Q(**{'aircraft_type__'+field: True}) for label, field in fields.items()}
    for label, count, total in attribute_values(flight, imported, conditions):
        if count:
            Weight.objects.update_or_create(user=instance.user, weight=label, defaults={'total': total})
        else:
            Weight.objects.filter(user=instance.user, weight=label).delete()


@receiver(post_save, sender=Imported)
@receiver(post_delete, sender=Imported)
@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Flight)
@receiver(post_save, sender=Aircraft)
@receiver(post_delete, sender=Aircraft)
def regs_update(sender, instance, dispatch_uid="regs_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    refresh_operating_rule_summaries(instance.user_id, using=kwargs.get('using') or instance._state.db or 'default')


def refresh_operating_rule_summaries(user_id, *, using='default'):
    """Aggregate operating-rule categories together; never load flight records."""
    from flights.operating_rules import OPERATING_RULE_CODES
    rules = OPERATING_RULE_CODES
    roles = ('pilot_in_command', 'second_in_command')
    flight_sums = {}
    imported_sums = {}
    for rule in rules:
        for role in roles:
            key = f'r{rule}_{role}'
            flight_sums[key] = Sum('duration', filter=(Q(operating_rule=rule) | Q(operating_rule='', legacy_operating_rules__contains=[rule])) & Q(**{role: True}))
            imported_sums[key] = Sum(role, filter=Q(**{f'is_{rule}': True}))

    with transaction.atomic(using=using):
        flights = Flight.objects.using(using).filter(user_id=user_id).exclude(simulator=True).aggregate(**flight_sums)
        imported = Imported.objects.using(using).filter(user_id=user_id).aggregate(**imported_sums)
        summaries = Regs.objects.using(using)
        # The unique (user, reg_type) constraint makes first-time creation safe.
        summaries.bulk_create([
            Regs(user_id=user_id, reg_type=rule) for rule in rules
        ], ignore_conflicts=True)
        rows = list(summaries.filter(user_id=user_id, reg_type__in=rules))
        for row in rows:
            for role in roles:
                key = f'r{row.reg_type}_{role}'
                setattr(row, role, round(flights[key] or 0, 1) + round(imported[key] or 0, 1))
        summaries.bulk_update(rows, roles)


@receiver(post_save, sender=TailNumber)
@receiver(post_delete, sender=TailNumber)
@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Flight)
@receiver(post_save, sender=Aircraft)
@receiver(post_delete, sender=Aircraft)
@receiver(post_save, sender=Imported)
@receiver(post_delete, sender=Imported)
def power_update(sender, instance, dispatch_uid="power_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    from flights.aircraft_characteristics import ENGINE_FIELDS
    # A hidden engine is not tracked as engine time, even if an older direct
    # import left an engine flag on a glider or balloon.
    flight = Flight.objects.filter(user=instance.user).exclude(simulator=True).exclude(
        Q(aircraft_type__aircraft_category='GL') | Q(aircraft_type__aircraft_category='LTA', aircraft_type__aircraft_class='BALLOON'))
    imported = Imported.objects.filter(user=instance.user).exclude(
        Q(aircraft_type__aircraft_category='GL') | Q(aircraft_type__aircraft_category='LTA', aircraft_type__aircraft_class='BALLOON'))
    values = {role: {} for role in ('PIC', 'SIC', 'Total')}
    conditions = {(label, engine): Q(**{'aircraft_type__'+engine: True, role: True})
                  for engine in ENGINE_FIELDS for label, role in (('PIC', 'pilot_in_command'), ('SIC', 'second_in_command'))}
    dated = flight.aggregate(**{label+'_'+engine: Sum('duration', filter=condition)
                               for (label, engine), condition in conditions.items()})
    historical = imported.aggregate(**{label+'_'+engine: Sum(role, filter=Q(**{'aircraft_type__'+engine: True}))
        for engine in ENGINE_FIELDS for label, role in (('PIC', 'pilot_in_command'), ('SIC', 'second_in_command'))})
    for engine in ENGINE_FIELDS:
        for label in ('PIC', 'SIC'):
            key = label+'_'+engine
            values[label][engine] = round(dated[key] or 0, 1)+round(historical[key] or 0, 1)
        values['Total'][engine] = values['PIC'][engine]+values['SIC'][engine]
    for role, defaults in values.items():
        Power.objects.update_or_create(user=instance.user, role=role, defaults=defaults)


@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Flight)
@receiver(post_save, sender=Aircraft)
@receiver(post_delete, sender=Aircraft)
@receiver(post_save, sender=Imported)
@receiver(post_delete, sender=Imported)
def endorsement_update(sender, instance, dispatch_uid="endorsement_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    user = instance.user

    flight = Flight.objects.filter(user=user).exclude(simulator=True)
    imported = Imported.objects.filter(user=user)

    from flights.summary_values import attribute_values
    fields = {'Simple': 'simple', 'Complex': 'compleks', 'High Performance': 'high_performance',
              'Tailwheel': 'tailwheel', 'Type Rating': 'requires_type'}
    conditions = {label: Q(**{'aircraft_type__'+field: True}) for label, field in fields.items()}
    for label, count, total in attribute_values(flight, imported, conditions):
        if count:
            row, _ = AircraftAttributeTotal.objects.get_or_create(user=user, attribute=label)
            row.total = total
            row.save()
        else:
            AircraftAttributeTotal.objects.filter(user=user, attribute=label).delete()
