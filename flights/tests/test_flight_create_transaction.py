from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from flights.models import Aircraft, Approach, Flight, Holding, MapData
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class FlightCreateTransactionTests(TransactionTestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('atomic_flight'))
        profile = self.user.profile
        profile.free_access = True
        profile.save(update_fields=['free_access'])
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172',
            aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        self.tail = self.aircraft.tailnumber_set.create(user=self.user, registration='NATOM')
        for code in ('IAH', 'MEM'):
            MapData.objects.create(icao='K'+code, iata=code, name=code, country='United States')
        self.client.force_login(self.user)
        self.url = reverse('flight_create')

    def payload(self):
        return {
            'date': '11/30/2026', 'aircraft_type': self.aircraft.pk,
            'registration': self.tail.pk, 'operating_rule': '91',
            'route': 'IAH-MEM', 'duration': '1.5', 'pilot_in_command': True, 'instrument': '0.1',
            'approach_set-TOTAL_FORMS': '2', 'approach_set-INITIAL_FORMS': '0',
            'approach_set-0-runway': '18R', 'approach_set-0-approach_type': 'ILS', 'approach_set-0-number': '1',
            'approach_set-1-runway': '18L', 'approach_set-1-approach_type': 'LPV', 'approach_set-1-number': '2',
            'holding_set-TOTAL_FORMS': '1', 'holding_set-INITIAL_FORMS': '0',
            'holding_set-0-hold': True,
        }

    def test_success_commits_flight_approaches_holding_and_totals(self):
        response = self.client.post(self.url, self.payload())
        self.assertEqual(response.status_code, 302)
        flight = Flight.objects.get(user=self.user)
        self.assertEqual(response.url, flight.get_absolute_url())
        self.assertEqual(set(flight.approach_set.values_list('approach_type', 'number')), {('ILS', 1), ('LPV', 2)})
        self.assertTrue(flight.holding_set.get().hold)
        self.assertEqual(self.user.alltotal_set.get(total='All').total_time, 1.5)

    def test_save_and_enter_lesson_details_links_the_new_flight(self):
        payload = self.payload()
        payload['after_save'] = 'lesson'
        response = self.client.post(self.url, payload)
        flight = Flight.objects.get(user=self.user)
        self.assertRedirects(response, reverse('endorsement_create', args=[flight.pk]), fetch_redirect_response=False)
        self.assertEqual(flight.approach_set.count(), 2)
        self.assertTrue(flight.dual)

    def test_dual_save_cannot_bypass_lesson_entry(self):
        payload = self.payload()
        payload.update(dual=True, after_save="detail")
        response = self.client.post(self.url, payload)
        flight = Flight.objects.get(user=self.user)
        self.assertRedirects(response, reverse("endorsement_create", args=[flight.pk]), fetch_redirect_response=False)
        self.assertTrue(flight.lesson_required)

    def test_lesson_action_applies_dual_role_exclusivity_before_validation(self):
        payload = self.payload()
        payload.update(after_save="lesson", solo=True, instructor=True, second_in_command=True)
        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 302)
        flight = Flight.objects.get(user=self.user)
        self.assertTrue(flight.dual)
        self.assertFalse(flight.solo or flight.instructor or flight.second_in_command)

    def test_enter_lesson_details_does_not_save_invalid_flight(self):
        payload = self.payload()
        payload.update(after_save='lesson', duration='0')
        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Flight.objects.exists())

    def test_invalid_inline_form_saves_nothing(self):
        payload = self.payload()
        payload['approach_set-1-number'] = '-1'
        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['approaches'].errors)
        self.assertFalse(Flight.objects.exists())
        self.assertFalse(Approach.objects.exists())
        self.assertFalse(Holding.objects.exists())

    def assert_failed_save_rolls_back(self, model, expected_holds):
        before_totals = list(self.user.alltotal_set.order_by('pk').values())
        callbacks = []
        original_save = model.save

        def fail_after_save(row, *args, **kwargs):
            result = original_save(row, *args, **kwargs)
            if model is Approach and Approach.objects.count() < 2:
                return result
            # Prove the failure occurs after real database writes, not before them.
            self.assertEqual(Flight.objects.count(), 1)
            self.assertEqual(Approach.objects.count(), 2)
            self.assertEqual(Holding.objects.count(), expected_holds)
            transaction.on_commit(lambda: callbacks.append('committed'))
            raise RuntimeError('Inline save failed')

        with patch.object(model, 'save', autospec=True, side_effect=fail_after_save):
            with self.assertRaisesMessage(RuntimeError, 'Inline save failed'):
                self.client.post(self.url, self.payload())
        self.assertFalse(Flight.objects.exists())
        self.assertFalse(Approach.objects.exists())
        self.assertFalse(Holding.objects.exists())
        self.assertEqual(list(self.user.alltotal_set.order_by('pk').values()), before_totals)
        self.assertEqual(callbacks, [])

    def test_approach_failure_rolls_back_flight_approaches_and_totals(self):
        self.assert_failed_save_rolls_back(Approach, expected_holds=0)

    def test_holding_failure_rolls_back_all_records_and_totals(self):
        self.assert_failed_save_rolls_back(Holding, expected_holds=1)

    def test_updated_dual_flight_returns_to_required_lesson_entry(self):
        created = self.client.post(self.url, self.payload())
        self.assertEqual(created.status_code, 302)
        flight = Flight.objects.get(user=self.user)
        payload = self.payload()
        payload.update(dual=True)
        payload['approach_set-INITIAL_FORMS'] = '2'
        for index, approach in enumerate(flight.approach_set.order_by('pk')):
            payload[f'approach_set-{index}-id'] = str(approach.pk)
        payload['holding_set-INITIAL_FORMS'] = '1'
        payload['holding_set-0-id'] = str(flight.holding_set.get().pk)
        response = self.client.post(reverse('flight_update', args=[flight.pk]), payload)
        self.assertRedirects(response, reverse('endorsement_create', args=[flight.pk]), fetch_redirect_response=False)
        flight.refresh_from_db()
        self.assertTrue(flight.dual)
