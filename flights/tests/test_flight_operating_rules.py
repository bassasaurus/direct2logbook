from datetime import date
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch
import csv
import io
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection, IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from api.revisions import flight_revision
from api.serializers import FlightSerializer
from flights.models import Aircraft, Flight, Regs, TailNumber, MapData
from flights.forms import FlightForm, TailNumberForm
from flights.operating_rules import OPERATING_RULE_CODES
from flights.summary_batch import batch_flight_summaries
from csv_app.validation import HEADERS, parse_csv, CSVValidationError
from csv_app.csv_import import _save_flights


@override_settings(SECURE_SSL_REDIRECT=False)
class FlightOperatingRuleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('flight-rule-owner')
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='B737', aircraft_category='A', aircraft_class='MEL')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N12345', is_135=True)
        self.user.profile.default_operating_rule = '121'
        self.user.profile.save(update_fields=['default_operating_rule'])
        MapData.objects.create(icao='KIAH', iata='IAH', name='Houston')
        MapData.objects.create(icao='KMEM', iata='MEM', name='Memphis')
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.attrs = dict(date=date(2026, 11, 28), aircraft_type=self.aircraft, registration=self.tail,
                          route='IAH-MEM', duration=Decimal('2.0'), pilot_in_command=True)

    def flight(self, **extra):
        if extra.get('simulator'): extra['legacy_device_metadata'] = True
        return Flight.objects.create(user=self.user, **{**self.attrs, **extra})

    def payload(self, **extra):
        return dict(date='11/28/2026', aircraft_type='B737', registration='N12345',
                    route='IAH-MEM', duration='2.0', pilot_in_command=True, approaches=[], **extra)

    def test_account_default_is_used_independently_of_tail(self):
        flight = self.flight()
        self.assertEqual(flight.operating_rule, '121')
        self.tail.is_135, self.tail.is_91 = False, True
        self.tail.save()
        flight.refresh_from_db()
        self.assertEqual(flight.operating_rule, '121')
        self.assertEqual(Regs.objects.get(user=self.user, reg_type='121').pilot_in_command, 2)

    def test_each_flight_can_override_the_same_tail(self):
        for code in OPERATING_RULE_CODES:
            self.flight(operating_rule=code)
        for code in OPERATING_RULE_CODES:
            self.assertEqual(Regs.objects.get(user=self.user, reg_type=code).pilot_in_command, 2)

    def test_default_change_does_not_reclassify_saved_flights(self):
        old = self.flight()
        response = self.api.patch('/api/mobile/flight-defaults/', {'operating_rule': '91'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        old.refresh_from_db()
        self.assertEqual(old.operating_rule, '121')
        self.assertEqual(self.flight().operating_rule, '91')
        self.assertEqual(self.api.get('/api/mobile/flight-defaults/').data, {'operating_rule':'91'})

    def test_invalid_rule_and_multiple_selections_cannot_save(self):
        for value in ('', '92', '91/135', ['91', '135']):
            response = self.api.post('/api/flights/', self.payload(operating_rule=value), format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn('operating_rule', response.data)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())

    def test_legacy_snapshot_cannot_allow_invalid_explicit_rule(self):
        flight = self.flight()
        Flight.objects.filter(pk=flight.pk).update(operating_rule='', legacy_operating_rules=[])
        flight.refresh_from_db()
        for code in ('92', '91/135'):
            response = self.api.patch(f'/api/flights/{flight.pk}/', {'operating_rule':code}, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn('operating_rule', response.data)
        response = self.api.patch(f'/api/flights/{flight.pk}/', {'remarks':'Historical update'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['operating_rule'], '')

    def test_api_omitted_update_keeps_recorded_rule(self):
        flight = self.flight(operating_rule='137')
        response = self.api.patch(f'/api/flights/{flight.pk}/', {'remarks':'Updated'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['operating_rule'], '137')

    def test_old_queued_revision_can_edit_without_overwriting_rule(self):
        flight = self.flight(operating_rule='135')
        old_revision = flight_revision(flight, include_operating_rule=False)
        response = self.api.post('/api/mobile/flight-sync/', {'action':'update',
            'operation_id':str(uuid.uuid4()), 'flight_id':flight.pk, 'base_revision':old_revision,
            'data':self.payload()}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['flight']['operating_rule'], '135')
        retry = self.api.post('/api/mobile/flight-sync/', {'action':'update',
            'operation_id':str(uuid.uuid4()), 'flight_id':flight.pk, 'base_revision':old_revision,
            'data':self.payload(operating_rule='91')}, format='json')
        self.assertEqual(retry.status_code, 409)

    def test_simulator_never_contributes_operating_rule_hours(self):
        flight = self.flight(simulator=True, operating_rule='121')
        self.assertEqual(flight.operating_rule, '')
        self.assertEqual(Regs.objects.get(user=self.user, reg_type='121').pilot_in_command, 0)

    def test_bulk_writes_apply_account_default_and_clear_sim_rule(self):
        rows = [Flight(user=self.user, **self.attrs), Flight(user=self.user, **self.attrs, simulator=True, legacy_device_metadata=True)]
        Flight.objects.bulk_create(rows)
        self.assertEqual([row.operating_rule for row in Flight.objects.filter(pk__in=[r.pk for r in rows]).order_by('pk')], ['121',''])

    def test_migration_preserves_single_ambiguous_missing_and_sim_history(self):
        with batch_flight_summaries(self.user):
            singles = self.flight()
            dual_tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N111', is_91=True, is_135=True)
            dual = self.flight(registration=dual_tail)
            missing_tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N222')
            missing = self.flight(registration=missing_tail)
            simulator = self.flight(simulator=True)
        migration = import_module('flights.migrations.0091_flight_legacy_operating_rules_flight_operating_rule_and_more')
        with connection.schema_editor() as editor:
            migration.snapshot_flight_rules(apps, editor)
        rows = [Flight.objects.get(pk=row.pk) for row in (singles, dual, missing, simulator)]
        self.assertEqual([(r.operating_rule, r.legacy_operating_rules) for r in rows],
                         [('135',None), ('',['91','135']), ('',[]), ('',None)])
        from flights.signal_extra import refresh_operating_rule_summaries
        refresh_operating_rule_summaries(self.user.pk)
        self.assertEqual(Regs.objects.get(user=self.user, reg_type='91').pilot_in_command, 2)
        self.assertEqual(Regs.objects.get(user=self.user, reg_type='135').pilot_in_command, 4)
        dual = rows[1]
        serializer = FlightSerializer(dual, data={'remarks':'Historical'}, partial=True, context={'request':SimpleNamespace(user=self.user)})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        dual.refresh_from_db()
        self.assertEqual(dual.legacy_operating_rules, ['91','135'])
        dual.operating_rule = '135'
        dual.save()
        self.assertIsNone(dual.legacy_operating_rules)

    def test_tail_form_has_no_operating_rule_controls(self):
        form = TailNumberForm({'aircraft':self.aircraft.pk, 'registration':'N444'}, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(set(form.fields), {'aircraft','registration'})

    def csv_rows(self, rules):
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(HEADERS + ['operating rules'])
        for rule in rules:
            writer.writerow(['2026-11-28','B737','N12345','IAH-MEM',2,2,0,0,0,0,0,1,0,0,0,0,0,0,'',rule])
        return parse_csv(output.getvalue())[0]

    def test_csv_same_tail_preserves_per_flight_rules_and_default_for_missing(self):
        rows = self.csv_rows(['Part 91','135',''])
        with batch_flight_summaries(self.user):
            _save_flights(self.user, rows)
        self.assertEqual(list(Flight.objects.filter(user=self.user).order_by('pk').values_list('operating_rule',flat=True)), ['91','135','121'])
        for rule in ('91','135','121'):
            self.assertEqual(Regs.objects.get(user=self.user,reg_type=rule).pilot_in_command, 2)
        with self.assertRaisesRegex(CSVValidationError, 'Operating rules'):
            self.csv_rows(['91/135'])

    def test_csv_accepts_far_and_legacy_part_labels(self):
        for value in ('91', 'Part 91', 'FAR 91', 'far 91'):
            with self.subTest(value=value):
                self.assertEqual(self.csv_rows([value])[0]['operating_rule'], '91')

    def test_web_form_defaults_and_explicit_override(self):
        form = FlightForm(user=self.user)
        self.assertEqual(form.initial['operating_rule'], '121')
        data = {**self.payload(operating_rule='91'), 'aircraft_type':self.aircraft.pk,'registration':self.tail.pk}
        form = FlightForm(data, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['operating_rule'], '91')

    def test_csv_review_freezes_the_missing_rule_default(self):
        from csv_app.flight_rules import apply_account_rule_default
        output = io.StringIO()
        csv.writer(output).writerows([HEADERS, ['2026-11-28','B737','N12345','IAH-MEM',2,2,0,0,0,0,0,1,0,0,0,0,0,0,'']])
        reviewed = apply_account_rule_default(output.getvalue(), self.user)
        self.user.profile.default_operating_rule = '91'
        self.user.profile.save(update_fields=['default_operating_rule'])
        parsed, _ = parse_csv(reviewed)
        self.assertEqual(parsed[0]['operating_rule'], '121')
        self.assertEqual(apply_account_rule_default(reviewed, self.user), reviewed)

    def test_database_rejects_invalid_or_missing_classifications(self):
        flight = self.flight()
        for code in ('92',''):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Flight.objects.filter(pk=flight.pk).update(operating_rule=code)

    def test_mobile_create_override_survives_receipt_replay(self):
        operation = {'operation_id':str(uuid.uuid4()), 'action':'create', 'data':self.payload(operating_rule='135')}
        first = self.api.post('/api/mobile/flight-sync/',operation,format='json')
        replay = self.api.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(first.status_code,200,first.data)
        self.assertEqual(first.data,replay.data)
        self.assertEqual(Flight.objects.filter(user=self.user).count(),1)
        self.assertEqual(first.data['flight']['operating_rule'],'135')

    def test_optional_account_default_requires_choice_on_new_actual_flights(self):
        response = self.api.patch('/api/mobile/flight-defaults/', {'operating_rule':''}, format='json')
        self.assertEqual(response.status_code,200,response.data)
        response = self.api.post('/api/flights/', self.payload(), format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('operating_rule',response.data)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        response = self.api.post('/api/flights/',self.payload(operating_rule='135'),format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['operating_rule'],'135')

    def test_checkbox_form_rejects_multiple_rules_and_unchecked_required_rule(self):
        from django.http import QueryDict
        data = QueryDict(mutable=True)
        data.update(date='11/28/2026', aircraft_type=str(self.aircraft.pk), registration=str(self.tail.pk),
                    route='IAH-MEM',duration='2.0',pilot_in_command='on',operating_rule_present='1')
        data.setlist('operating_rule',['91','135'])
        form = FlightForm(data,user=self.user)
        self.assertIn('operating_rule', form.errors)
        flight = self.flight()
        data.setlist('operating_rule',[])
        form = FlightForm(data,user=self.user,instance=flight)
        self.assertIn('operating_rule',form.errors)
        flight.refresh_from_db()
        self.assertEqual(flight.operating_rule,'121')

    def test_background_partial_save_cannot_overwrite_a_changed_rule(self):
        stale = self.flight(operating_rule='91')
        current = Flight.objects.get(pk=stale.pk)
        current.operating_rule = '135'
        current.save(update_fields=['operating_rule'])
        stale.remarks = 'Background update'
        stale.save(update_fields=['remarks'])
        current.refresh_from_db()
        self.assertEqual(current.operating_rule,'135')

    def test_older_revision_does_not_authorize_deleting_a_changed_rule(self):
        flight = self.flight(operating_rule='91')
        old_revision = flight_revision(flight, include_operating_rule=False)
        flight.operating_rule = '135'
        flight.save()
        response = self.api.post('/api/mobile/flight-sync/',{'operation_id':str(uuid.uuid4()),
            'action':'delete','flight_id':flight.pk,'base_revision':old_revision},format='json')
        self.assertEqual(response.status_code,409)
        self.assertTrue(Flight.objects.filter(pk=flight.pk).exists())
