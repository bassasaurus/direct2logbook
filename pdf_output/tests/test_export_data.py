"""The renderer consumes a complete, verified snapshot, never live ORM rows."""
from dataclasses import FrozenInstanceError
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import copy
import uuid
from unittest.mock import patch

import pdfplumber
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from endorsement.encryption import encrypt_payload
from endorsement.endorsements import digest
from endorsement.models import Endorsement, EndorsementInvalidation
from endorsement.test_signing_security import KEY
from flights.models import Aircraft, Approach, Flight, Imported, TailNumber
from flights.summary_batch import rebuild_flight_summaries
from flights.tests.factories import with_part_91_default
from pdf_output.export_data import prepare_export
from pdf_output.rendering import render_pdf


@override_settings(SIGNATURE_ENCRYPTION_KEYS=[KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class PreparedExportTests(TestCase):
    record_count = 12

    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user(
            'prepared-export', first_name='TEST ONLY', last_name='Sample Pilot'))
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172',
            aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='TESTONLY')
        rows = []
        for index in range(self.record_count):
            simulator = index in (6, 18)
            rows.append(Flight(user=self.user, aircraft_type=self.aircraft,
                registration=None if simulator else self.tail, date=date(2026, 8, 1) + timedelta(days=index),
                route='' if simulator else ('IAH-AUS-DFW-OKC-DEN-SLC-LAS-LAX' if index % 3 == 0 else 'IAH-MEM'),
                duration='1.5', pilot_in_command=not simulator, dual=simulator,
                night=0 if simulator else '.2', instrument=0 if simulator else '.3',
                simulated_instrument='1.0' if simulator else 0,
                landings_day=0 if simulator else 1, landings_night=0 if simulator else 1,
                night_full_stop_count=None if simulator else 1,
                simulator=simulator, device_type='FFS' if simulator else '',
                device_id='TEST-DEVICE' if simulator else '',
                remarks='TEST ONLY: Holds and navigation practice.' if index % 2 == 0 else ''))
        self.rows = Flight.objects.bulk_create(rows)
        for index in (0, 2, 6):
            for number, kind in enumerate(('ILS', 'LOC', 'LPV', 'VOR')[:3 if index == 2 else 4], 1):
                Approach.objects.create(flight_object=self.rows[index], approach_type=kind, number=number,
                    runway='01', airport='' if self.rows[index].simulator else 'IAH')
        Imported.objects.create(user=self.user, aircraft_type=self.aircraft,
            total_time='12.3', pilot_in_command='10.0', second_in_command='2.3')
        rebuild_flight_summaries(self.user, [self.aircraft.pk])
        self.signed = [self.signed_record('LES', flight=self.rows[index],
            body=('Slow flight, stalls, navigation, landings. ' * (18 if index == 2 else 1))) for index in (0, 2, 6)]
        self.signed.append(self.signed_record('GND', body='TEST ONLY: Weather and flight planning.'))
        self.signed.append(self.signed_record('BFR', body='TEST ONLY: Flight review completed.'))
        expired = self.signed_record('A05', body='TEST ONLY: Historical solo authorization.', expires='2020-01-01')
        self.signed.append(expired)
        invalid = self.signed_record('BFR', body='TEST ONLY: Invalidated historical record.')
        EndorsementInvalidation.objects.create(endorsement=invalid, actor_id=self.user.pk, reason='TEST ONLY correction')
        self.signed.append(invalid)
        profile = self.user.profile
        profile.set_signature_strokes([[[.1, .2], [.4, .6], [.8, .3]]])
        profile.save(update_fields=['encrypted_signature'])

    def signed_record(self, kind, *, flight=None, body, expires=None):
        document = {'kind': kind, 'pilot_name': 'TEST ONLY Sample Pilot', 'instructor_name': 'TEST ONLY Instructor',
            'instructor_certificate': '0000000CFI', 'instructor_date_type': 'RE',
            'instructor_end_date': '2027-10-31', 'details': {'detail_1': body, 'detail_2': '1.2'}}
        if expires:
            document['authorization_expires'] = expires
        payload = {'document': document, 'body': body, 'strokes': [[[.1, .2], [.7, .5]]],
            'aspect_ratio': 3, 'signed_at': '2026-10-01T18:00:00Z', 'signing_audit': {'signing_timezone': 'UTC'}}
        if flight:
            payload['signing_audit']['training_record'] = {'date': flight.date.isoformat(), 'duration': '1.5',
                'aircraft': 'C172', 'registration': 'TESTONLY', 'route': flight.route}
        return Endorsement.objects.create(user=self.user, kind=kind, completed_date=date(2026, 10, 1),
            flight=flight, flight_index=flight.pk if flight else None, submission_id=uuid.uuid4(),
            encrypted_data=encrypt_payload({'endorsement': payload}, self.user.pk),
            fingerprint=digest(payload), request_fingerprint=digest(payload))

    def test_both_layouts_render_without_database_or_storage_access(self):
        for layout in ('standard', 'traditional'):
            with self.subTest(layout=layout):
                data = prepare_export(self.user, sample=True, include_training=True, layout=layout)
                with self.assertNumQueries(0), patch('django.core.files.storage.default_storage.open',
                        side_effect=AssertionError('Rendering must not read storage')):
                    result = render_pdf(data)
                with pdfplumber.open(BytesIO(result)) as pdf:
                    text = '\n'.join(page.extract_text() or '' for page in pdf.pages)
                for required in ('TEST-DEVICE', 'Ground Training', 'Signed Endorsements', '0000000CFI', 'EXPIRED', 'INVALID'):
                    self.assertIn(required, text)

    def test_prepared_records_are_detached_and_stable_after_live_edits(self):
        data = prepare_export(self.user, sample=True, include_training=True)
        flight = next(row for row in data.flights if row.pk == self.rows[1].pk)
        Flight.objects.filter(pk=flight.pk).update(remarks='Changed after preparation')
        self.assertNotEqual(flight.remarks, 'Changed after preparation')
        self.assertFalse(hasattr(flight, 'save'))
        self.assertFalse(hasattr(flight.aircraft_type, 'save'))
        with self.assertRaises(FrozenInstanceError):
            flight.duration = Decimal('99')
        with self.assertNumQueries(0):
            render_pdf(data)

    def test_rendering_preserves_signed_payloads_fingerprints_and_prepared_details(self):
        before = list(Endorsement.objects.values('pk', 'encrypted_data', 'fingerprint'))
        data = prepare_export(self.user, sample=True, include_training=True)
        original = copy.deepcopy(data.lessons)
        render_pdf(data)
        self.assertEqual(data.lessons, original)
        self.assertEqual(list(Endorsement.objects.values('pk', 'encrypted_data', 'fingerprint')), before)

    def test_sample_cap_applies_before_flight_and_simulator_partition(self):
        extra = [Flight(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026, 9, 1), route='IAH-MEM', duration='1.0') for _ in range(45)]
        Flight.objects.bulk_create(extra)
        for layout in ('standard', 'traditional'):
            data = prepare_export(self.user, sample=True, include_training=True, layout=layout)
            self.assertEqual(len(data.flights) + len(data.simulators), 50)

    def test_omitted_sections_do_not_prepare_other_training_records(self):
        data = prepare_export(self.user, sections=['flights'])
        self.assertFalse(data.lessons or data.endorsements or data.ground)
        self.assertNotIn(self.rows[6].pk, [row.pk for row in data.flights])

    def test_signature_is_loaded_once_before_rendering_multiple_pages(self):
        from pdf_output.export_data import signature_data
        with patch('pdf_output.export_data.signature_data', wraps=signature_data) as signature:
            data = prepare_export(self.user, include_training=True)
            render_pdf(data)
        signature.assert_called_once_with(self.user)

    def test_signed_snapshots_are_verified_once_during_preparation(self):
        read = Endorsement.signed_data.fget
        reads = {}

        def verified(record):
            reads[record.pk] = reads.get(record.pk, 0) + 1
            return read(record)

        with patch.object(Endorsement, 'signed_data', property(verified)):
            data = prepare_export(self.user, include_training=True)
            prepared_reads = reads.copy()
            render_pdf(data)
        self.assertEqual(reads, prepared_reads)
        self.assertEqual(set(reads), {record.pk for record in self.signed})
        self.assertTrue(all(count == 1 for count in reads.values()))

    def test_invalid_options_are_rejected_before_database_reads(self):
        for kwargs in ({'layout': 'unknown'}, {'sections': ['unknown']}):
            with self.subTest(kwargs=kwargs), self.assertNumQueries(0), self.assertRaises(ValueError):
                prepare_export(self.user, **kwargs)
