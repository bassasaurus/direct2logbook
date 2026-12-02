"""Regression coverage for field/signer gaps found against FAA AC 61-65K."""
from datetime import timedelta
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from . import test_catalog as fixtures
from .catalog import CATALOG, field_specs, presentation
from .catalog_api import catalog_response, preview_response
from .endorsements import EndorsementForm


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],SIGNATURE_ENCRYPTION_KEY_FILE='')
class CatalogAuditTests(TestCase):
    setUp=fixtures.CatalogTests.setUp
    payload=fixtures.CatalogTests.payload
    data=fixtures.CatalogTests.data
    form=fixtures.CatalogTests.form

    def test_all_sample_placeholders_have_fields_or_explicit_server_derivations(self):
        from string import Formatter
        for kind,row in CATALOG.items():
            form=self.form(kind)
            known=set(form.fields)|{'document_number_clause','optional_limitations','annual_review_date'}
            placeholders={name for _,name,_,_ in Formatter().parse(row['body']) if name}
            self.assertFalse(placeholders-known,(kind,placeholders-known))
            if kind not in ('LES', 'GND'):self.assertEqual(row['reviewed_sample_id'],'A.'+row['reference'].rsplit('A.',1)[1])

    def test_grade_is_available_when_the_sample_includes_it_and_blank_keeps_legacy_records_valid(self):
        self.client.force_login(self.user)
        for kind in ('A26','BFR','IPC','A72','A78','A83','A84','A88','A94'):
            self.assertTrue(presentation(kind)['shows_pilot_grade'])
            form=self.form(kind,pilot_grade='Commercial Pilot')
            self.assertTrue(form.is_valid(),form.errors)
            self.assertFalse(form.fields['pilot_grade'].widget.is_hidden)
            self.assertIn('Commercial Pilot',form.cleaned_data['expected_body'])
            blank=self.form(kind,pilot_grade='')
            self.assertTrue(blank.is_valid(),blank.errors)
            self.assertNotIn(', ,',blank.cleaned_data['expected_body'])
            self.assertContains(self.client.get(reverse('endorsement_new')+'?kind='+kind),'name="pilot_grade"')
        self.assertFalse(presentation('A19')['shows_pilot_grade'])

    def test_cfii_knowledge_test_and_towing_clauses_are_consistent_with_the_selection(self):
        for paragraph,name in [('(2)','Flight Instructor'),('(3)','Instrument Instructor')]:
            form=self.form('A46',detail_1=paragraph,detail_2='')
            self.assertTrue(form.is_valid(),form.errors)
            self.assertIn(name+' Knowledge Test',form.cleaned_data['expected_body'])
        for value,wording in CATALOG['A84']['fields'][0]['choices']:
            form=self.form('A84',detail_1=value)
            self.assertTrue(form.is_valid(),form.errors)
            self.assertIn('while '+value,form.cleaned_data['expected_body'])
            self.assertNotIn('towing simulated',form.cleaned_data['expected_body'])
        for value,plural in [('a glider','gliders'),('an unpowered ultralight vehicle','unpowered ultralight vehicles')]:
            form=self.form('A85',detail_1=value,detail_2='contradictory old value')
            self.assertTrue(form.is_valid(),form.errors)
            self.assertEqual(form.document()['details']['detail_2'],plural)

    def test_ground_instructor_can_certify_ground_retest_training_but_not_flight_training(self):
        valid=self.form('A77',issuer_role='ground_instructor',detail_1='ground',detail_3='knowledge')
        self.assertTrue(valid.is_valid(),valid.errors)
        for training in ('flight','flight and ground'):
            form=self.form('A77',issuer_role='ground_instructor',detail_1=training)
            self.assertFalse(form.is_valid());self.assertIn('detail_1',form.errors)

    def test_inspector_and_examiner_credentials_have_distinct_valid_paths(self):
        for kind in ('A63','A67'):
            asi=self.form(kind,issuer_role='faa_asi',signer_position='FAA Aviation Safety Inspector',instructor_certificate='',designation_expiration='')
            self.assertTrue(asi.is_valid(),asi.errors)
            missing=self.form(kind,issuer_role='designated_examiner',instructor_certificate='',designation_expiration='')
            self.assertFalse(missing.is_valid())
            self.assertIn('instructor_certificate',missing.errors);self.assertIn('designation_expiration',missing.errors)
            dpe=self.form(kind,issuer_role='designated_examiner',instructor_certificate='DPE-12345',designation_expiration=(self.day+timedelta(days=30)).isoformat())
            self.assertTrue(dpe.is_valid(),dpe.errors)
            expired=self.form(kind,issuer_role='designated_examiner',designation_expiration=(self.day-timedelta(days=1)).isoformat())
            self.assertFalse(expired.is_valid());self.assertIn('designation_expiration',expired.errors)
        for kind in ('A21','A56','A90'):
            form=self.form(kind,signer_position='')
            self.assertFalse(form.is_valid());self.assertIn('signer_position',form.errors)

    def test_optional_solo_limits_do_not_create_empty_claims_and_ultralight_notice_is_historical(self):
        form=self.form('A76',detail_2='',authorization_days='')
        self.assertTrue(form.is_valid(),form.errors)
        self.assertNotIn('Limitations: .',form.cleaned_data['expected_body'])
        self.assertNotIn('authorization_expires',form.document())
        row=CATALOG['A87']
        self.assertNotIn('A87',[row['kind'] for row in catalog_response(self.user)['catalog']])
        self.assertIn('before January 31, 2012',row['guidance'])
        valid=self.form('A87')
        self.assertTrue(valid.is_valid(),valid.errors)
        self.assertIn('12.5 hours of aeronautical experience',valid.cleaned_data['expected_body'])
        form=self.form('A87',signer_organization='')
        self.assertFalse(form.is_valid());self.assertIn('signer_organization',form.errors)

    def test_a78_certifies_category_class_knowledge_and_proficiency_without_type_rating_claim(self):
        row=CATALOG['A78']
        self.assertEqual(len(row['fields']),1)
        self.assertEqual(len(row['fields'][0]['choices']),14)
        for rating,_ in row['fields'][0]['choices']:
            form=self.form('A78',detail_1=rating)
            self.assertTrue(form.is_valid(),form.errors)
            body=form.cleaned_data['expected_body']
            self.assertIn(rating,body)
            self.assertIn('14 CFR § 61.63(b) or (c)',body)
            self.assertIn('competent in the appropriate aeronautical knowledge areas',body)
            self.assertIn('proficient in the appropriate areas of operation',body)
            self.assertIn('prepared for the practical test for that rating',body)
            self.assertNotIn('type rating',body.lower())
            self.assertNotIn('detail_2',form.fields);self.assertNotIn('detail_3',form.fields)
            self.assertNotIn('authorization_expires',form.document())
        for rating in ('','B737','Unknown'):
            form=self.form('A78',detail_1=rating)
            self.assertFalse(form.is_valid());self.assertIn('detail_1',form.errors)
        result,_=preview_response(self.user,self.data('A78',detail_1='Airplane - Multiengine Land'))
        self.assertTrue(result['valid'],result['errors'])
        self.assertNotIn('type rating',result['body'].lower())
        schema=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A78')
        self.assertEqual(schema['fields'][0]['name'],'detail_1')
        self.assertEqual(schema['fields'][0]['type'],'choice')
        self.assertEqual({field['name'] for field in schema['fields']},{'detail_1','issuer_role'})

    def test_every_required_common_field_is_rejected_consistently_by_shared_validation(self):
        for kind in CATALOG:
            base=self.form(kind)
            self.assertTrue(base.is_valid(),base.errors)
            for name in ('pilot_name','pilot_email','instructor_name','instructor_email','completed_date'):
                form=self.form(kind,**{name:''})
                self.assertFalse(form.is_valid(),(kind,name));self.assertIn(name,form.errors)
            if base.fields['pilot_certificate'].required:
                self.assertFalse(self.form(kind,pilot_certificate='').is_valid(),kind)
            if base.fields['aircraft_model'].required:
                self.assertFalse(self.form(kind,aircraft_model='').is_valid(),kind)
