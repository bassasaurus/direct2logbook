"""Training navigation, flight linkage and historical signature compatibility."""
import json
import uuid
from datetime import timedelta
from django.urls import reverse
from django.utils import timezone
from django.db import IntegrityError, transaction
from endorsement import test_endorsements as fixtures
from endorsement.endorsements import EndorsementForm, endorsement_text, capture_request_digest, digest
from endorsement.models import Endorsement
from django.test import TestCase, override_settings
from cryptography.fernet import Fernet


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class TrainingTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp
    payload = fixtures.EndorsementTests.payload
    sign = fixtures.EndorsementTests.sign
    sign_form = fixtures.EndorsementTests.sign_form

    def independent(self, kind='BFR', **changes):
        data=self.payload(kind)
        data.update(completed_date=self.day.isoformat(),platform='aircraft',category='A' if kind=='IPC' else '',flight_index=self.flight.pk)
        data.update(changes)
        data['expected_body']=endorsement_text(data)
        return data

    def test_training_navigation_requires_training_link_and_has_no_certificate_selector(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('training')), reverse('endorsement_catalog'))
        self.assertContains(self.client.get(reverse('endorsement_catalog')), reverse('endorsement_new')+'?kind=')
        self.assertContains(self.client.get(reverse('endorsement_new')), 'Pre-Solo Aeronautical Knowledge')
        page=self.client.get(reverse('endorsement_create',args=[self.flight.pk]))
        self.assertNotContains(page,'Choose Certificate')
        self.assertContains(page,'Pilot Certificate Number')
        self.assertContains(page,'Email Instructor to Sign')
        self.assertNotContains(page,'signature-pad-wrapper')
        form=EndorsementForm(self.independent(flight_index=''),user=self.user,details_only=True)
        self.assertTrue(form.is_valid(),form.errors)

    def test_flight_shortcut_prefills_values_and_link_cannot_be_removed(self):
        self.client.force_login(self.user)
        form=self.client.get(reverse('endorsement_create',args=[self.flight.pk])).context['form']
        self.assertEqual(form['flight_index'].value(),self.flight.pk)
        self.assertEqual(form['completed_date'].value(),self.day)
        self.assertEqual(form['aircraft_model'].value(),'C172')
        data=self.independent(flight_index='');data.update(kind='LES',detail_1='Slow flight and stalls',issuer_role='flight_instructor')
        form=EndorsementForm(data,flight=self.flight,user=self.user)
        self.assertFalse(form.is_valid());self.assertIn('flight_index',form.errors)

    def test_index_is_automatic_hidden_and_omitted_posts_still_link_the_originating_flight(self):
        from .models import EndorsementInvitation
        from .encryption import decrypt_payload
        self.client.force_login(self.user)
        url=reverse('endorsement_create',args=[self.flight.pk])
        page=self.client.get(url)
        self.assertContains(page,f'type="hidden" name="flight_index" value="{self.flight.pk}"')
        self.assertNotContains(page,'type="number" name="flight_index"')
        self.assertNotContains(page,'Link the flight or training session completed.')
        data=self.payload();data.update(kind='LES',detail_1='Slow flight and stalls',issuer_role='flight_instructor');data.pop('flight_index',None)
        response=self.client.post(url,data)
        self.assertEqual(response.status_code,302)
        invitation=EndorsementInvitation.objects.get(user=self.user)
        self.assertEqual(invitation.flight_id,self.flight.pk)
        self.assertEqual(decrypt_payload(invitation.encrypted_data,self.user.pk)['invitation']['flight_index'],self.flight.pk)

    def test_foreign_or_missing_link_rejected_without_disclosing_details(self):
        from flights.models import Aircraft,TailNumber,Flight
        aircraft=Aircraft.objects.create(user=self.other,aircraft_type='PA28',aircraft_category='A',aircraft_class='SEL')
        tail=TailNumber.objects.create(user=self.other,aircraft=aircraft,registration='N67890',is_91=True)
        foreign=Flight.objects.bulk_create([Flight(user=self.other,aircraft_type=aircraft,registration=tail,date=self.day,route='IAH-IAH',duration='1.0')])[0]
        for index in (foreign.pk,9999999):
            form=EndorsementForm(self.independent(flight_index=index),user=self.user,details_only=True)
            self.assertFalse(form.is_valid());self.assertIn('flight_index',form.errors)
        self.assertFalse(Endorsement.objects.exists())

    def test_completion_date_ipc_details_and_platform_validated_before_invitation(self):
        for changes,field in [({'completed_date':''},'completed_date'),
             ({'completed_date':(timezone.localdate()+timedelta(days=1)).isoformat()},'completed_date'),
             ({'category':''},'category'),({'aircraft_model':''},'aircraft_model'),({'platform':'ATD'},'platform')]:
            data=self.independent('IPC');data.update(changes)
            form=EndorsementForm(data,user=self.user,details_only=True)
            self.assertFalse(form.is_valid());self.assertIn(field,form.errors)

    def test_account_api_and_pdf_isolation(self):
        item,_=self.sign('IPC')
        listing=self.api.get('/api/mobile/endorsements/')
        self.assertEqual(len(listing.data['endorsements']),1)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['endorsements'],[])
        self.assertEqual(self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/').status_code,404)

    def test_legacy_request_fingerprint_omits_new_fields_not_in_original_request(self):
        data=self.payload('IPC');form=EndorsementForm(data,flight=self.flight)
        old_capture={}
        for name,field in form.fields.items():
            if name in ('issuing_instructor','signature','completed_date','platform','category','flight_index','verification_id','verification_code','supersedes','correction_reason','supporting_flights'):continue
            value=field.clean(field.widget.value_from_datadict(data,{},name))
            old_capture[name]=value.isoformat() if hasattr(value,'isoformat') else str(value) if name=='submission_id' else value
        self.assertEqual(capture_request_digest(data,self.flight.pk),digest({'flight_index':self.flight.pk,'capture':old_capture}))

    def test_database_prevents_linking_one_flight_to_another_index(self):
        with self.assertRaises(IntegrityError),transaction.atomic():
            Endorsement.objects.bulk_create([Endorsement(user=self.user,flight=self.flight,flight_index=self.flight.pk+1,
                submission_id=uuid.uuid4(),kind='BFR',completed_date=self.day,encrypted_data='unused',fingerprint='0'*64,request_fingerprint='0'*64)])
