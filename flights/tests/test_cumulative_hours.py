from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from endorsement import test_endorsements as fixtures
from flights.cumulative_hours import with_cumulative_category_hours
from flights.models import Aircraft, Flight, TailNumber


class CumulativeCategoryHoursTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp

    def add(self, aircraft=None, user=None, **values):
        defaults = dict(user=user or self.user, aircraft_type=aircraft or self.aircraft,
                        date=self.day, duration=Decimal('2.0'), operating_rule='91', pilot_in_command=True)
        defaults.update(values)
        if defaults.get('simulator'):
            defaults.update(device_type='FTD', device_id='TEST DEVICE')
        else:
            defaults['route'] = 'IAH-HOU'
            defaults['registration'] = TailNumber.objects.get_or_create(user=defaults['user'], aircraft=defaults['aircraft_type'], registration='NTEST'+str(defaults['aircraft_type'].pk))[0]
        return Flight.objects.bulk_create([Flight(**defaults)])[0]

    def test_same_class_accumulates_across_models_in_date_and_pk_order(self):
        other_model = Aircraft.objects.create(user=self.user, aircraft_type='PA28', aircraft_category='A', aircraft_class='SEL')
        second = self.add(aircraft=other_model)
        self.add(date=self.day + timedelta(days=1), duration=Decimal('8.0'))
        selected = with_cumulative_category_hours(Flight.objects.filter(pk=second.pk)).get()
        self.assertEqual(selected.cumulative_category_hours, Decimal('3.5'))
        first = with_cumulative_category_hours(Flight.objects.filter(pk=self.flight.pk)).get()
        self.assertEqual(first.cumulative_category_hours, Decimal('1.5'))

    def test_other_owners_classes_and_simulators_do_not_inflate_totals(self):
        multi = Aircraft.objects.create(user=self.user, aircraft_type='PA44', aircraft_category='A', aircraft_class='MEL')
        self.add(aircraft=multi, date=self.day-timedelta(days=1), duration=Decimal('5.0'))
        foreign = Aircraft.objects.create(user=self.other, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        self.add(aircraft=foreign, user=self.other, date=self.day-timedelta(days=1))
        sim = self.add(simulator=True, operating_rule='', date=self.day-timedelta(days=1))
        selected = with_cumulative_category_hours(Flight.objects.filter(pk=self.flight.pk)).get()
        self.assertEqual(selected.cumulative_category_hours, Decimal('1.5'))
        self.assertIsNone(with_cumulative_category_hours(Flight.objects.filter(pk=sim.pk)).get().cumulative_category_hours)
