"""Stable imports and canonical document contracts across the service split."""
from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from . import endorsements, forms, documents, signing_service
from .catalog import CATALOG


class EndorsementDocumentContractTests(SimpleTestCase):
    def values(self, **changes):
        data = dict(kind='BFR', pilot_name='Test Pilot', pilot_grade='Private Pilot',
            pilot_certificate='1234567', pilot_email='student@example.test', aircraft_model='C172',
            instructor_name='Test Instructor', instructor_certificate='7654321CFI',
            instructor_email='instructor@example.test', instructor_date_type='RE',
            instructor_end_date=date(2027, 2, 28), completed_date=date(2026, 11, 30),
            platform='aircraft', category='A')
        return {**data, **changes}

    def test_bfr_document_and_wording_preserve_the_signed_format_without_database_reads(self):
        values = self.values()
        original = deepcopy(values)
        document = documents.build_document(values, detail_names=[], catalog_entry=None)
        self.assertEqual(document, {**values, 'instructor_end_date':'2027-02-28',
            'completed_date':'2026-11-30', 'template_version':'FAA-61-65K-2025-11-14-v1'})
        self.assertEqual(documents.endorsement_text(document),
            'I certify that Test Pilot, Private Pilot, 1234567, has satisfactorily completed '
            'a flight review of 14 CFR § 61.56(a) on Nov 30, 2026.')
        self.assertEqual(values, original)

    def test_ground_details_keep_string_coercion_and_optional_credential_dates(self):
        from decimal import Decimal
        values = self.values(kind='GND', issuing_instructor=True, pilot_certificate='',
            aircraft_model='', instructor_date_type='', instructor_end_date=None,
            detail_1='Weather and performance', detail_2=Decimal('1.5'), issuer_role='ground_instructor')
        document = documents.build_document(values,
            detail_names=['detail_1','detail_2','issuer_role'], catalog_entry=CATALOG['GND'])
        self.assertEqual(document['details'], {'detail_1':'Weather and performance',
            'detail_2':'1.5','issuer_role':'ground_instructor'})
        self.assertEqual(document['instructor_end_date'], '')
        self.assertTrue(document['issuing_instructor'])
        self.assertEqual(values['detail_2'], Decimal('1.5'))

    def test_signature_payload_preserves_flight_reference_and_canonical_hash(self):
        document = documents.build_document(self.values(), detail_names=[], catalog_entry=None)
        body = documents.endorsement_text(document)
        form = SimpleNamespace(document=lambda: document, cleaned_data={
            'expected_body':body, 'strokes':[[[.1,.2],[.7,.5]]], 'stroke_aspect_ratio':3,
            'signed_at':datetime(2026,11,30,12,tzinfo=timezone.utc)})
        payload = documents.signing_payload(form, SimpleNamespace(pk=34,logbook_number=12))
        self.assertEqual(payload, {'flight_reference':'12','document':document,'body':body,
            'strokes':[[[.1,.2],[.7,.5]]],'aspect_ratio':3,'flight_index':34,
            'signed_at':'2026-11-30T12:00:00+00:00'})
        self.assertEqual(documents.digest(payload), 'ef55ac5bafc564e3d9bf94ec49c86ff58862d900dc927db72fa7bbd13d14619e')
        standalone = documents.signing_payload(form, None)
        self.assertIsNone(standalone['flight_index'])
        self.assertIsNone(standalone['flight_reference'])

    def test_legacy_exports_are_the_actual_new_form_and_service(self):
        self.assertIs(endorsements.EndorsementForm, forms.EndorsementForm)
        self.assertIs(endorsements.capture_request_digest, forms.capture_request_digest)
        for name in ('digest','endorsement_text','consent_for'):
            self.assertIs(getattr(endorsements,name),getattr(documents,name))
        for name in ('sign_endorsement','_sign_endorsement','update_reminder','reset_corrected_reminder'):
            self.assertIs(getattr(endorsements,name),getattr(signing_service,name))
        for name in ('TEMPLATE_VERSION','RESPONSIBILITY','CONSENT_VERSION','CONSENT'):
            self.assertEqual(getattr(endorsements,name),getattr(documents,name))
