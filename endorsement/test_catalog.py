"""Reviewed catalog, entry-point enforcement and immutable signing regressions."""
import json
from datetime import timedelta
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.core import mail
from endorsement import test_endorsements as fixtures
from .catalog import CATALOG, field_specs
from .endorsements import EndorsementForm, capture_request_digest, sign_endorsement
from .invitations import invitation_form
from .test_delivery_support import send_invitation
from .verification import send_challenge
from .models import Endorsement, EndorsementInvitation
from profile.models import Reminder


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],SIGNATURE_ENCRYPTION_KEY_FILE='')
class CatalogTests(TestCase):
    setUp=fixtures.EndorsementTests.setUp
    payload=fixtures.EndorsementTests.payload

    def data(self,kind,**changes):
        data=self.payload()
        data.update(kind=kind,completed_date=self.day.isoformat(),platform='aircraft',category='A',supporting_flights=[])
        for spec in field_specs(kind):
            value=spec.get('initial','Example')
            if spec['type']=='choice':value=spec['choices'][0][0]
            if spec['type']=='date':value=(self.day if spec.get('on_or_before_endorsement') else self.day+timedelta(days=3)).isoformat()
            if spec['type']=='integer':value=spec.get('initial',3)
            if spec['type']=='decimal':value='12.5'
            data[spec['name']]=value
        data.update(changes)
        if data.get('issuer_role') == 'ground_instructor' and 'instructor_certificate' not in changes:
            data['instructor_certificate'] = '7654321'
        return data

    def form(self,kind,**changes):
        origin=None if CATALOG[kind].get('hidden_from_new') else CATALOG[kind]['origins'][0]
        return EndorsementForm(self.data(kind,**changes),flight=self.flight if origin=='flight' else None,user=self.user,details_only=True,origin=origin)

    def test_every_reviewed_template_renders_without_unfilled_tokens_or_page_headers(self):
        self.assertEqual(len(CATALOG),93)
        self.assertEqual(CATALOG['A03']['group'],'solo')
        self.assertEqual(CATALOG['A77']['group'],'knowledge')
        for kind,entry in CATALOG.items():
            with self.subTest(kind=kind):
                form=self.form(kind)
                self.assertTrue(form.is_valid(),form.errors)
                body=form.cleaned_data['expected_body']
                for token in ['{','}','[',']','Appendix A','ENDORSEMENTS','11/14/25']:
                    self.assertNotIn(token,body)
                self.assertIn('Pat Pilot',body)
                self.assertTrue(body.endswith('.'))
                if kind not in ('LES', 'GND'):self.assertTrue(entry['reference'].startswith('FAA AC 61-65K A.'))
        for kind in ('A22','A40','A41','A95','A96'):self.assertNotIn(kind,CATALOG)

    def test_faa_titles_are_shared_by_forms_links_and_mobile_and_snapshot_titles_cannot_override_them(self):
        from .catalog import short_label,display_label
        self.assertEqual(short_label('A02'),'Review of Deficiencies Identified on Airman Knowledge Test')
        self.assertEqual(short_label('A03'),'Pre-Solo Aeronautical Knowledge')
        self.assertEqual(short_label('A36'),'Private Pilot - Aeronautical Knowledge Test')
        self.assertEqual(short_label('BFR'),'Completion of a Flight Review')
        self.assertEqual(short_label('IPC'),'Completion of an Instrument Proficiency Check (IPC)')
        self.assertEqual(display_label('A36'),'Private Pilot - Aeronautical Knowledge Test (FAA - A36)')
        self.client.force_login(self.user)
        page=self.client.get(reverse('endorsement_new')+'?kind=A36')
        self.assertContains(page,'Aeronautical Knowledge Test')
        response=self.api.get('/api/mobile/endorsements/catalog/')
        entry=next(row for row in response.data['catalog'] if row['kind']=='A36')
        self.assertEqual(entry['label'],short_label('A36'))
        self.assertEqual(entry['faa_designator'],'FAA - A36')
        self.assertEqual(entry['navigation_label'],'Private Pilot')
        self.assertTrue(next(field for field in entry['fields'] if field['name']=='detail_1')['hidden'])
        self.assertTrue(EndorsementForm(user=self.user,initial={'kind':'A36'}).fields['detail_1'].widget.is_hidden)
        knowledge=next(group for group in page.context['catalog_groups'] if group['key']=='knowledge')
        self.assertEqual(next(row for row in knowledge['entries'] if row['kind']=='A36')['label'],'Private Pilot')
        self.assertNotIn('Private Pilot — Knowledge Test',page.content.decode())

    def test_solo_cross_country_titles_distinguish_training_from_trip_approval(self):
        from .catalog import short_label, navigation_label
        expected = {
            'A09': 'Solo Cross-Country Flight - Training and Proficiency',
            'A10': 'Solo Cross-Country Flight - Specific Flight Approval',
        }
        self.client.force_login(self.user)
        entries = {row['kind']: row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog']}
        for kind, title in expected.items():
            with self.subTest(kind=kind):
                self.assertEqual(short_label(kind), title)
                self.assertEqual(navigation_label(kind), title)
                self.assertEqual(entries[kind]['label'], title)
                self.assertEqual(entries[kind]['navigation_label'], title)
                schema = self.api.get('/api/mobile/endorsements/form/', {'kind': kind})
                self.assertEqual(schema.status_code, 200)
                self.assertEqual(schema.data['title'], title)
                page = self.client.get(reverse('endorsement_new'), {'kind': kind})
                self.assertContains(page, title)
                self.assertEqual(CATALOG[kind]['label'], 'Solo cross-country flight')

    def test_ambiguous_airspace_and_spin_titles_identify_the_pilot_or_instructor(self):
        from .catalog import short_label, navigation_label
        prefixes = {
            'A15': 'Student Pilot (Sport or Recreational)',
            'A16': 'Student Pilot (Sport or Recreational)',
            'A23': 'Sport Pilot', 'A35': 'Recreational Pilot',
            'A49': 'Flight Instructor', 'A58': 'Sport Pilot Flight Instructor',
        }
        self.client.force_login(self.user)
        entries = {row['kind']: row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog']}
        for kind, prefix in prefixes.items():
            with self.subTest(kind=kind):
                title = short_label(kind)
                self.assertTrue(title.startswith(prefix + ' - '))
                self.assertEqual(navigation_label(kind), title)
                self.assertEqual(entries[kind]['label'], title)
                self.assertEqual(entries[kind]['navigation_label'], title)
                schema = self.api.get('/api/mobile/endorsements/form/', {'kind': kind})
                self.assertEqual(schema.status_code, 200)
                self.assertEqual(schema.data['title'], title)
                self.assertContains(self.client.get(reverse('endorsement_new'), {'kind': kind}), title)
        for first, second in [('A23','A35'), ('A49','A58'), ('A12','A15'), ('A13','A16')]:
            self.assertNotEqual(short_label(first), short_label(second))

    def test_seven_navigation_groups_match_web_and_mobile_without_changing_test_rules(self):
        from .catalog import catalog_groups, available_for_new, navigation_group
        groups = [group for group in catalog_groups('training') if group['entries']]
        expected = ['solo', 'knowledge', 'practical', 'reviews', 'privileges', 'instructor', 'administrative']
        self.assertEqual([group['key'] for group in groups], expected)
        grouped = [row['kind'] for group in groups for row in group['entries']]
        available = {kind for kind, row in CATALOG.items() if 'training' in row['origins'] and available_for_new(kind)}
        self.assertEqual(set(grouped), available)
        self.assertEqual(len(grouped), len(available))
        mobile = self.api.get('/api/mobile/endorsements/catalog/').data
        self.assertEqual({row['kind']: row['group'] for row in mobile['catalog']},
                         {row['kind']: group['key'] for group in groups for row in group['entries']})
        self.assertNotIn('other', mobile['groups'])
        self.client.force_login(self.user)
        page = self.client.get(reverse('endorsement_catalog'))
        for group in groups:
            self.assertContains(page, group['label'])
        self.assertNotContains(page, 'Other Endorsements')
        for kind, group in {'BFR':'reviews', 'IPC':'reviews', 'A19':'reviews', 'A72':'privileges',
                            'A23':'privileges', 'A49':'instructor', 'A59':'instructor', 'A14':'administrative'}.items():
            self.assertEqual(navigation_group(kind), group)
            self.assertEqual(CATALOG[kind]['group'], 'other')
        self.assertEqual(CATALOG['A03']['group'], 'solo')
        self.assertEqual(CATALOG['A77']['group'], 'knowledge')
        self.assertEqual(CATALOG['A37']['group'], 'practical')
        self.assertNotIn('LES', grouped)
        self.assertNotIn('GND', grouped)

    def test_template_specific_fields_are_required_and_choices_are_constrained(self):
        for kind in CATALOG:
            for spec in field_specs(kind):
                if spec['required']:
                    with self.subTest(kind=kind,field=spec['name']):
                        form=self.form(kind,**{spec['name']:''})
                        self.assertFalse(form.is_valid());self.assertIn(spec['name'],form.errors)
        for kind in ('A46','A49','A83','A92'):
            name=next(spec['name'] for spec in field_specs(kind) if spec['type']=='choice')
            form=self.form(kind,**{name:'invented'})
            self.assertFalse(form.is_valid());self.assertIn(name,form.errors)

    def test_lesson_details_allow_two_thousand_characters_without_truncating(self):
        form = self.form('LES', detail_1='X' * 2000)
        self.assertEqual(form.fields['detail_1'].max_length, 2000)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIn('X' * 2000, form.cleaned_data['expected_body'])
        invalid = self.form('LES', detail_1='X' * 2001)
        self.assertFalse(invalid.is_valid())
        self.assertIn('detail_1', invalid.errors)

    def test_lesson_details_are_the_only_new_flight_linked_record_and_do_not_complete_checks(self):
        self.client.force_login(self.user)
        url=reverse('endorsement_create',args=[self.flight.pk])
        page=self.client.get(url)
        self.assertEqual(page.context['form']['kind'].value(),'LES')
        self.assertEqual(page.context['form']['aircraft_model'].value(),'C172')
        self.assertEqual(page.context['form']['completed_date'].value(),self.flight.date)
        self.assertNotContains(page,'data-endorsement-kind=')
        catalog=self.api.get(f'/api/mobile/endorsements/catalog/?flight_id={self.flight.pk}').data
        self.assertEqual([row['kind'] for row in catalog['catalog']],['LES'])
        data=self.data('LES',detail_1='Slow flight and power-off stalls')
        self.assertEqual(self.client.post(url,data).status_code,302)
        invitation=EndorsementInvitation.objects.get()
        from .instructor_details import complete_details, SIGNER_FIELDS
        invitation=complete_details(invitation,{key:data.get(key,'') for key in SIGNER_FIELDS})
        signed=invitation_form(invitation,{'strokes':[[[.1,.2],[.7,.4]]], 'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':True})
        self.assertTrue(signed.is_valid(),signed.errors)
        item=sign_endorsement(self.user,None,signed,invitation=invitation)
        self.assertEqual(item.flight_id,self.flight.pk)
        self.assertIn('Slow flight and power-off stalls',item.signed_data['body'])
        self.assertIn('C172',item.signed_data['body'])
        self.assertFalse(Reminder.objects.exists())
        self.assertEqual(len(self.client.get(reverse('training')).context['endorsements']),0)
        self.assertEqual(len(self.api.get('/api/mobile/endorsements/').data['endorsements']),0)
        self.assertEqual(len(self.api.get(f'/api/mobile/flights/{self.flight.pk}/endorsements/').data['endorsements']),1)

    def test_training_has_separate_solo_heading_and_all_categories_start_collapsed(self):
        self.client.force_login(self.user)
        page=self.client.get(reverse('endorsement_catalog'))
        groups=page.context['catalog_groups']
        solo=next(group for group in groups if group['key']=='solo')
        self.assertEqual(solo['label'],'Solo Endorsements')
        self.assertTrue({'A03','A06','A10','A61','A65','A76'}.issubset({row['kind'] for row in solo['entries']}))
        self.assertContains(page,'endorsement-group-arrow')
        self.assertNotContains(page,'<details open')
        self.assertNotContains(page,'<details class="mb-3" open')
        for kind in ('BFR','IPC','A04','A06'):
            form=self.form(kind)
            self.assertTrue(form.is_valid(),form.errors)
            self.assertIsNone(form.selected_flight)
        self.assertFalse(self.form('BFR',flight_index=self.flight.pk).is_valid())

    def test_named_test_selection_prefills_the_test_without_locking_custom_details(self):
        for kind,name in [('A36','Private Pilot'),('A37','Private Pilot'),('A38','Commercial Pilot'),('A17','Sport Pilot')]:
            form=EndorsementForm(user=self.user,details_only=True,initial={'kind':kind})
            self.assertEqual(form['detail_1'].value(),name)
            self.assertFalse(form.fields['detail_1'].widget.attrs.get('readonly',False))
        data=self.data('A36',detail_1='Private Pilot — Airplane')
        form=EndorsementForm(data,user=self.user,details_only=True,origin='training')
        self.assertTrue(form.is_valid(),form.errors)
        self.assertIn('Private Pilot — Airplane Knowledge Test',form.cleaned_data['expected_body'])

    def test_practical_test_names_are_specific_and_shared_by_navigation_and_mobile(self):
        from .catalog import PRACTICAL_TESTS, short_label, navigation_label
        from .catalog_api import catalog_response
        self.assertEqual(set(PRACTICAL_TESTS),{kind for kind,row in CATALOG.items() if row['group']=='practical'})
        rows={row['kind']:row for row in catalog_response(self.user)['catalog']}
        for kind,(navigation,heading) in PRACTICAL_TESTS.items():
            self.assertEqual(navigation_label(kind),navigation)
            self.assertEqual(short_label(kind),heading)
            if CATALOG[kind].get('hidden_from_new'):
                self.assertNotIn(kind,rows)
            else:
                self.assertEqual(rows[kind]['navigation_label'],navigation)
                self.assertEqual(rows[kind]['label'],heading)
            self.assertIn('Practical Test',heading)
        for kind in ('A20','A30','A37','A39'):
            form=EndorsementForm(user=self.user,details_only=True,initial={'kind':kind})
            self.assertTrue(form.fields['detail_1'].widget.is_hidden)
            self.assertTrue(form['detail_1'].value())
        self.assertFalse(EndorsementForm(user=self.user,initial={'kind':'A79'}).fields['detail_1'].widget.is_hidden)
        self.client.force_login(self.user)
        page=self.client.get(reverse('endorsement_new')+'?kind=A37')
        self.assertEqual(page.context['endorsement_title'],'Private Pilot - Practical Test')

    def test_reviewed_pre_solo_forms_accept_a_blank_or_supplied_student_certificate(self):
        for kind in ('A03','A04','A05','A06','A07'):
            for number in ('','1234567'):
                with self.subTest(kind=kind,number=number):
                    form=self.form(kind,pilot_certificate=number)
                    self.assertTrue(form.is_valid(),form.errors)
                    self.assertFalse(form.fields['pilot_certificate'].required)
                    self.assertEqual(form.fields['pilot_certificate'].label,'Student Pilot Certificate Number (Optional)')
                    self.assertEqual(form.fields['aircraft_model'].label,'Aircraft Make and Model')
                    if kind in ('A06','A07'):
                        self.assertEqual(form.fields['completed_date'].label,'Qualifying Training Date')

    def test_night_pre_solo_requires_make_model_and_anchors_expiry_to_training(self):
        form=self.form('A05',aircraft_model='')
        self.assertFalse(form.is_valid());self.assertIn('aircraft_model',form.errors)
        form=self.form('A05',aircraft_model='Cessna 172',pilot_certificate='',authorization_days=14)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.fields['completed_date'].label,'Night Training Date')
        self.assertIn('Cessna 172',form.cleaned_data['expected_body'])
        self.assertEqual(form.document()['authorization_expires'],(self.day+timedelta(days=14)).isoformat())
        row=next(row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog'] if row['kind']=='A05')
        self.assertTrue(row['needs_aircraft']);self.assertFalse(row['needs_pilot_certificate'])

    def test_nearby_airport_has_one_limitations_field_and_optional_certificate_and_expiration(self):
        for kind in ('A08','A11'):
            with self.subTest(kind=kind):
                form=self.form(kind,pilot_certificate='',authorization_days='',detail_2='Ceiling 3000 ft; visibility 5 SM; crosswind 8 kt.')
                self.assertTrue(form.is_valid(),form.errors)
                self.assertFalse(form.fields['pilot_certificate'].required)
                self.assertFalse(form.fields['authorization_days'].required)
                self.assertNotIn('weather_limitations',form.fields)
                self.assertEqual(form.cleaned_data['expected_body'].count('Ceiling 3000 ft; visibility 5 SM; crosswind 8 kt.'),1)
                self.assertNotIn('authorization_expires',form.document())
                row=next(row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog'] if row['kind']==kind)
                self.assertNotIn('weather_limitations',[field['name'] for field in row['fields']])
                limitations=next(field for field in row['fields'] if field['name']=='detail_2')
                self.assertEqual(limitations['type'],'textarea')
                self.assertFalse(row['needs_pilot_certificate'])
                if kind == 'A11':self.assertEqual(form.fields['completed_date'].label,'Training Completion Date')

    def test_cross_country_training_requires_a_recognized_category_and_make_model(self):
        for category in ('Airplane','Rotorcraft','Glider','Lighter-Than-Air','Powered-Lift','Powered Parachute','Weight-Shift-Control Aircraft'):
            form=self.form('A09',detail_1=category,pilot_certificate='')
            self.assertTrue(form.is_valid(),form.errors)
            self.assertIn(category,form.cleaned_data['expected_body'])
            self.assertFalse(form.fields['pilot_certificate'].required)
            self.assertEqual(form.fields['completed_date'].label,'Training Completion Date')
            self.assertEqual(form.fields['aircraft_model'].label,'Aircraft Make and Model')
        for changes,field in (({'detail_1':''},'detail_1'),({'detail_1':'Commercial'},'detail_1'),({'aircraft_model':''},'aircraft_model')):
            form=self.form('A09',**changes)
            self.assertFalse(form.is_valid());self.assertIn(field,form.errors)
        row=next(row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog'] if row['kind']=='A09')
        self.assertEqual(row['fields'][0]['type'],'choice')
        self.assertEqual(len(row['fields'][0]['choices']),7)

    def test_specific_trip_has_one_limitations_field_and_no_generic_duration(self):
        restrictions='Visibility 5 SM; crosswind 8 kt.'
        form=self.form('A10',pilot_certificate='',detail_5=restrictions)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertFalse(form.fields['pilot_certificate'].required)
        self.assertNotIn('weather_limitations',form.fields)
        self.assertNotIn('authorization_days',form.fields)
        self.assertEqual(form.fields['completed_date'].label,'Planning Review Date')
        self.assertEqual(form.fields['aircraft_model'].label,'Aircraft Make and Model')
        self.assertEqual(form.cleaned_data['expected_body'].count(restrictions),1)
        self.assertIn('Planning reviewed on',form.cleaned_data['expected_body'])
        self.assertNotIn('authorization_expires',form.document())
        self.assertNotIn('Valid through',form.cleaned_data['expected_body'])
        row=next(row for row in self.api.get('/api/mobile/endorsements/catalog/').data['catalog'] if row['kind']=='A10')
        self.assertNotIn('authorization_days',[field['name'] for field in row['fields']])
        self.assertNotIn('weather_limitations',[field['name'] for field in row['fields']])
        self.assertEqual(next(field for field in row['fields'] if field['name']=='detail_5')['type'],'textarea')

    def test_new_trip_approval_rejects_past_dates_on_web_and_mobile_using_utc(self):
        from datetime import datetime, timezone as dt_timezone
        now=datetime(2026,11,28,0,5,tzinfo=dt_timezone.utc)
        with timezone.override('America/Los_Angeles'),patch('endorsement.endorsements.timezone.now',return_value=now):
            for day,valid in (('2026-11-27',False),('2026-11-28',True),('2026-11-29',True)):
                with self.subTest(day=day):
                    data=self.data('A10',completed_date='2026-11-26',detail_4=day)
                    form=EndorsementForm(data,user=self.user,details_only=True,origin='training')
                    self.assertEqual(form.is_valid(),valid,form.errors)
                    if not valid:self.assertIn('detail_4',form.errors)
                    mobile=self.api.post('/api/mobile/endorsements/catalog/',data,format='json')
                    self.assertEqual(mobile.data['valid'],valid,mobile.data)
                    self.client.force_login(self.user)
                    web=self.client.post(reverse('endorsement_preview'),data=json.dumps(data),content_type='application/json')
                    self.assertEqual(web.json()['valid'],valid,web.json())
            response=self.api.post('/api/mobile/endorsements/invite/',self.data('A10',completed_date='2026-11-26',detail_4='2026-11-27'),format='json')
            self.assertEqual(response.status_code,400)
            self.assertIn('detail_4',response.data['errors'])
            self.assertFalse(EndorsementInvitation.objects.exists())

    def test_trip_invitation_is_rechecked_after_midnight_but_signed_history_is_unchanged(self):
        import re
        today=timezone.now().date()
        form=self.form('A10',detail_4=today.isoformat())
        self.assertTrue(form.is_valid(),form.errors)
        invitation=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        path=re.search(r'/training/sign/[^\s]+/',mail.outbox[-1].body).group()
        next_day=timezone.now()+timedelta(days=1)
        with patch('endorsement.endorsements.timezone.now',return_value=next_day):
            pending=invitation_form(invitation,details_only=True)
            self.assertFalse(pending.is_valid());self.assertIn('detail_4',pending.errors)
        signed=invitation_form(invitation,{'strokes':[[[.1,.2],[.7,.4]]], 'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':True})
        self.assertTrue(signed.is_valid(),signed.errors)
        item=sign_endorsement(self.user,None,signed,invitation=invitation)
        ciphertext,fingerprint,payload=item.encrypted_data,item.fingerprint,item.signed_data
        with patch('endorsement.endorsements.timezone.now',return_value=next_day):
            item.refresh_from_db()
            self.assertEqual(item.encrypted_data,ciphertext)
            self.assertEqual(item.fingerprint,fingerprint)
            self.assertEqual(item.signed_data,payload)
            self.client.force_login(self.user)
            self.assertEqual(self.client.get(reverse('endorsement_detail',args=[item.pk])).status_code,200)
            self.assertEqual(self.client.get(reverse('endorsement_pdf',args=[item.pk])).status_code,200)
            from django.test import Client
            self.assertContains(Client().get(path),'Endorsement Signed')

    def test_entry_points_are_enforced_by_web_and_mobile_not_only_filtered(self):
        self.client.force_login(self.user)
        listing=self.client.get(reverse('training'))
        self.assertNotContains(listing,'Add from Flight')
        self.assertNotContains(listing,'Signed Endorsements')
        self.assertNotContains(listing,'Add from Training')
        self.assertContains(listing,reverse('endorsement_catalog'))
        choices=self.client.get(reverse('endorsement_catalog'))
        self.assertContains(choices,'Knowledge Tests')
        self.assertContains(choices,'Practical Tests')
        self.assertContains(choices,reverse('endorsement_new')+'?kind=A36')
        training=self.client.get(reverse('endorsement_new'))
        self.assertContains(training,'Pre-Solo Aeronautical Knowledge')
        self.assertContains(training,'type="hidden" name="kind"')
        self.assertContains(training,'<h4 id="endorsement-title" tabindex="-1">Pre-Solo Aeronautical Knowledge</h4>')
        self.assertNotContains(training,'aria-label="Title"')
        self.assertNotContains(training,'<select name="kind"')
        self.assertNotIn(('BFR','Flight Review (BFR)'),list(training.context['form'].fields['kind'].choices))
        for kind,flight_origin in [('A03',True),('A06',True),('BFR',True),('IPC',True),('LES',False)]:
            with self.subTest(kind=kind):
                url=f'/api/mobile/flights/{self.flight.pk}/endorsements/invite/' if flight_origin else '/api/mobile/endorsements/invite/'
                response=self.api.post(url,self.data(kind),format='json')
                self.assertEqual(response.status_code,400)
                self.assertIn('kind',response.data['errors'])
        self.assertFalse(EndorsementInvitation.objects.exists())
        for path in ['/api/mobile/endorsements/catalog/',f'/api/mobile/endorsements/catalog/?flight_id={self.flight.pk}']:
            response=self.api.get(path)
            self.assertEqual(response.status_code,200)
            expected='flight' if 'flight_id' in path else 'training'
            self.assertTrue(all(expected in row['origins'] for row in response.data['catalog']))

    def test_solo_duration_uses_training_date_exact_days_and_rejects_more_than_90(self):
        for kind in ('A05','A06','A07','A61','A65'):
            for days in (1,14,90):
                with self.subTest(kind=kind,days=days):
                    form=self.form(kind,authorization_days=days,weather_limitations='Ceiling 3000 ft; visibility 5 SM; crosswind 8 kt.')
                    self.assertTrue(form.is_valid(),form.errors)
                    self.assertEqual(form.document()['authorization_expires'],(self.day+timedelta(days=days)).isoformat())
                    self.assertIn('crosswind 8 kt',form.cleaned_data['expected_body'])
            for days in (0,91):
                form=self.form(kind,authorization_days=days)
                self.assertFalse(form.is_valid());self.assertIn('authorization_days',form.errors)
        self.flight.date=self.day-timedelta(days=100)
        form=self.form('A06',completed_date=self.flight.date.isoformat())
        self.assertFalse(form.is_valid());self.assertIn('authorization_days',form.errors)
        self.flight.date=self.day
        form=self.form('A06',completed_date=timezone.localdate().isoformat())
        self.assertTrue(form.is_valid(),form.errors)
        # Planned solo cross-country does not silently get a 90-day authorization.
        form=self.form('A10',authorization_days='')
        self.assertTrue(form.is_valid(),form.errors)
        self.assertNotIn('authorization_expires',form.document())
        self.assertNotIn('90 days',form.cleaned_data['expected_body'])

    def test_citizenship_verification_requires_description_but_not_certificate_or_document_number(self):
        from .catalog_api import catalog_response, preview_response
        for certificate in ('','1234567'):
            for number in ('','AB123456'):
                form=self.form('A14',pilot_certificate=certificate,detail_1='U.S. Passport',detail_2=number)
                self.assertTrue(form.is_valid(),form.errors)
                self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
                self.assertFalse(form.fields['pilot_certificate'].required)
                self.assertFalse(form.fields['detail_2'].required)
                self.assertNotIn('authorization_days',form.fields)
                self.assertNotIn('weather_limitations',form.fields)
                self.assertNotIn('authorization_expires',form.document())
                body=form.cleaned_data['expected_body']
                self.assertIn('U.S. Passport',body)
                self.assertEqual('Document Number' in body,bool(number))
                self.assertNotIn('()',body)
                if number:self.assertIn(number,body)
                result,_=preview_response(self.user,self.data('A14',pilot_certificate=certificate,detail_1='U.S. Passport',detail_2=number))
                self.assertTrue(result['valid'],result['errors'])
                self.assertIsNone(result['authorization_preview'])
        invalid=self.form('A14',detail_1='')
        self.assertFalse(invalid.is_valid());self.assertIn('detail_1',invalid.errors)
        row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A14')
        self.assertFalse(row['needs_aircraft']);self.assertFalse(row['needs_pilot_certificate'])
        self.assertIn('five years after expiration or discontinuance of use',row['guidance'])
        self.client.force_login(self.user)
        page=self.client.get(reverse('endorsement_new')+'?kind=A14')
        self.assertContains(page,'Document Description')
        self.assertContains(page,'Document Number (Optional')
        html = page.content.decode()
        student = html.split('endorsement-pilot-column', 1)[1].split('endorsement-instructor-column', 1)[0]
        self.assertIn('id="id_detail_1"', student)
        self.assertIn('id="id_detail_2"', student)
        instructor = html.split('endorsement-instructor-column', 1)[1].split('endorsement-preview-column', 1)[0]
        self.assertNotIn('id="id_detail_1"', instructor)
        self.assertNotIn('id="id_detail_2"', instructor)

    def test_sport_recreational_airspace_expiration_uses_training_not_written_date(self):
        from .catalog_api import preview_response, catalog_response
        training=self.day-timedelta(days=10)
        written=self.day
        data=self.data('A15',completed_date=written.isoformat(),detail_4=training.isoformat(),
            detail_1='Houston Class B',detail_2='KSGR',detail_3='Visibility 5 SM; crosswind 8 kt.',pilot_certificate='',authorization_days=90)
        form=EndorsementForm(data,user=self.user,details_only=True,origin='training')
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
        self.assertFalse(form.fields['pilot_certificate'].required)
        self.assertNotIn('weather_limitations',form.fields)
        expires=(training+timedelta(days=90)).isoformat()
        self.assertEqual(form.document()['authorization_expires'],expires)
        self.assertEqual(form.document()['authorization_training_date'],training.isoformat())
        self.assertIn('Houston Class B',form.cleaned_data['expected_body'])
        self.assertIn('KSGR',form.cleaned_data['expected_body'])
        self.assertIn('from qualifying training',form.cleaned_data['expected_body'])
        preview,_=preview_response(self.user,{'kind':'A15','completed_date':written.isoformat(),'detail_4':training.isoformat(),'authorization_days':'90'})
        self.assertFalse(preview['valid'])
        self.assertEqual(preview['authorization_preview']['expires'],expires)
        later=self.form('A15',completed_date=timezone.now().date().isoformat(),detail_4=training.isoformat())
        self.assertTrue(later.is_valid(),later.errors)
        self.assertEqual(later.document()['authorization_expires'],expires)
        for days in ('',0,91):
            invalid=self.form('A15',authorization_days=days)
            self.assertFalse(invalid.is_valid());self.assertIn('authorization_days',invalid.errors)
        shorter=self.form('A15',detail_4=training.isoformat(),authorization_days=30)
        self.assertTrue(shorter.is_valid(),shorter.errors)
        self.assertEqual(shorter.document()['authorization_expires'],(training+timedelta(days=30)).isoformat())
        future=self.form('A15',detail_4=(written+timedelta(days=1)).isoformat())
        self.assertFalse(future.is_valid());self.assertIn('detail_4',future.errors)
        stale=self.form('A15',detail_4=(written-timedelta(days=100)).isoformat())
        self.assertFalse(stale.is_valid());self.assertIn('authorization_days',stale.errors)
        missing=self.form('A15',detail_4='')
        self.assertFalse(missing.is_valid());self.assertIn('detail_4',missing.errors)
        row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A15')
        self.assertEqual(row['authorization_training_date_field'],'detail_4')
        self.assertFalse(row['needs_aircraft']);self.assertFalse(row['needs_pilot_certificate'])
        invitation=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        signed=invitation_form(invitation,{'strokes':[[[.1,.2],[.3,.4]]],'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':True})
        self.assertTrue(signed.is_valid(),signed.errors)
        item=sign_endorsement(self.user,None,signed,invitation=invitation)
        self.assertEqual(item.signed_data['document']['authorization_expires'],expires)
        self.assertEqual(item.signed_data['body'],form.cleaned_data['expected_body'])

    def test_sport_recreational_airport_conditions_expiry_on_airspace(self):
        from .catalog_api import preview_response, catalog_response
        training=self.day-timedelta(days=10)
        expires=(training+timedelta(days=90)).isoformat()
        for airspace in ('B','C','D'):
            form=self.form('A16',pilot_certificate='',detail_1='KSGR',detail_3=airspace,detail_4=training.isoformat())
            self.assertTrue(form.is_valid(),form.errors)
            self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
            self.assertFalse(form.fields['pilot_certificate'].required)
            self.assertNotIn('weather_limitations',form.fields)
            self.assertEqual(form.document()['authorization_expires'],expires)
            self.assertIn('from qualifying training',form.cleaned_data['expected_body'])
            for days in ('',0,91):
                invalid=self.form('A16',detail_3=airspace,authorization_days=days)
                self.assertFalse(invalid.is_valid());self.assertIn('authorization_days',invalid.errors)
            stale=self.form('A16',detail_3=airspace,detail_4=(self.day-timedelta(days=100)).isoformat())
            self.assertFalse(stale.is_valid());self.assertIn('authorization_days',stale.errors)
        for days in ('',90):
            other=self.form('A16',pilot_certificate='',detail_1='Example Towered Airport',detail_3='OTHER',
                detail_4=(self.day-timedelta(days=100)).isoformat(),authorization_days=days)
            self.assertTrue(other.is_valid(),other.errors)
            self.assertNotIn('authorization_expires',other.document())
            self.assertNotIn('Valid through',other.cleaned_data['expected_body'])
            self.assertNotIn('90 days',other.cleaned_data['expected_body'])
            self.assertIsNone(other.authorization_preview())
        for airspace in ('','E','INVALID'):
            invalid=self.form('A16',detail_3=airspace)
            self.assertFalse(invalid.is_valid());self.assertIn('detail_3',invalid.errors)
        future=self.form('A16',detail_3='OTHER',detail_4=(self.day+timedelta(days=1)).isoformat())
        self.assertFalse(future.is_valid());self.assertIn('detail_4',future.errors)
        row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A16')
        days=next(field for field in row['fields'] if field['name']=='authorization_days')
        self.assertEqual(days['visible_when'],{'field':'detail_3','values':['B','C','D']})
        self.assertTrue(days['required_when_visible'])
        for airspace,expected in [('B',expires),('OTHER',None)]:
            preview,_=preview_response(self.user,self.data('A16',detail_3=airspace,detail_4=training.isoformat()))
            self.assertTrue(preview['valid'],preview['errors'])
            self.assertEqual(preview['authorization_preview']['expires'] if preview['authorization_preview'] else None,expected)

    def test_sport_pilot_knowledge_test_uses_endorsement_date_and_optional_student_certificate(self):
        from .catalog_api import catalog_response, preview_response
        from .catalog import short_label
        for certificate in ('','1234567'):
            for issuer in ('flight_instructor','ground_instructor'):
                form=self.form('A17',pilot_certificate=certificate,issuer_role=issuer)
                self.assertTrue(form.is_valid(),form.errors)
                self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
                self.assertFalse(form.fields['pilot_certificate'].required)
                self.assertTrue(form.fields['detail_1'].widget.is_hidden)
                self.assertIn('Sport Pilot Knowledge Test',form.cleaned_data['expected_body'])
                self.assertIn('Endorsement dated',form.cleaned_data['expected_body'])
                self.assertNotIn('authorization_days',form.fields)
                self.assertNotIn('weather_limitations',form.fields)
                self.assertNotIn('authorization_expires',form.document())
        row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A17')
        self.assertEqual(row['label'],'Sport Pilot - Aeronautical Knowledge Test')
        self.assertEqual(row['navigation_label'],'Sport Pilot')
        self.assertFalse(row['needs_aircraft']);self.assertFalse(row['needs_pilot_certificate'])
        preview,_=preview_response(self.user,self.data('A17',pilot_certificate=''))
        self.assertTrue(preview['valid'],preview['errors'])
        self.assertIsNone(preview['authorization_preview'])

    def test_additional_sport_privilege_recommendation_restricts_category_class_and_keeps_certificate_optional(self):
        from .catalog_api import catalog_response, preview_response
        choices=[value for value,_ in CATALOG['A18']['fields'][0]['choices']]
        self.assertEqual(len(choices),8)
        for value in choices:
            for certificate in ('','1234567'):
                form=self.form('A18',detail_1=value,pilot_certificate=certificate)
                self.assertTrue(form.is_valid(),form.errors)
                self.assertFalse(form.fields['pilot_certificate'].required)
                self.assertEqual(form.fields['pilot_certificate'].label,'Pilot Certificate Number (Optional)')
                self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
                self.assertIn(value,form.cleaned_data['expected_body'])
                self.assertNotIn('authorization_days',form.fields)
                self.assertNotIn('weather_limitations',form.fields)
                self.assertNotIn('authorization_expires',form.document())
        for value in ('','Airplane - Single-Engine Land','Rotorcraft - Helicopter','Powered-Lift','Unknown'):
            form=self.form('A18',detail_1=value)
            self.assertFalse(form.is_valid());self.assertIn('detail_1',form.errors)
        wrong=self.form('A18',detail_1='Glider',issuer_role='ground_instructor')
        self.assertFalse(wrong.is_valid());self.assertIn('issuer_role',wrong.errors)
        row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']=='A18')
        self.assertFalse(row['needs_aircraft']);self.assertFalse(row['needs_pilot_certificate'])
        self.assertEqual(row['fields'][0]['type'],'choice')
        self.assertIn('A different authorized instructor conducts the check',row['guidance'])
        preview,_=preview_response(self.user,self.data('A18',detail_1='Glider',pilot_certificate=''))
        self.assertTrue(preview['valid'],preview['errors'])
        self.assertIsNone(preview['authorization_preview'])
        invitation_form_=self.form('A18',detail_1='Glider',pilot_certificate='')
        self.assertTrue(invitation_form_.is_valid(),invitation_form_.errors)
        invitation=send_invitation(self.user,invitation_form_,lambda path:'http://testserver'+path)
        signed=invitation_form(invitation,{'strokes':[[[.1,.2],[.3,.4]]],'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':True})
        self.assertTrue(signed.is_valid(),signed.errors)
        item=sign_endorsement(self.user,None,signed,invitation=invitation)
        self.assertEqual(item.signed_data['document']['details']['detail_1'],'Glider')
        self.assertEqual(item.signed_data['document']['pilot_certificate'],'')

    def _assert_class_b_expiration(self,kind):
        from .catalog_api import catalog_response, preview_response
        from .endorsement_pdf import endorsement_pdf
        start=timezone.now().replace(hour=23,minute=50,second=0,microsecond=0)
        written=start.date()-timedelta(days=3)
        expires=(written+timedelta(days=90)).isoformat()
        with patch('django.utils.timezone.now',return_value=start):
            form=self.form(kind,completed_date=written.isoformat(),pilot_certificate='',authorization_days=90,
                           detail_1='Houston Class B',detail_2='Visibility 5 SM; crosswind 8 kt.')
            self.assertTrue(form.is_valid(),form.errors)
            self.assertEqual(form.fields['completed_date'].label,'Endorsement Date')
            self.assertFalse(form.fields['pilot_certificate'].required)
            self.assertNotIn('weather_limitations',form.fields)
            self.assertNotIn('detail_3',form.fields)
            self.assertEqual(form.fields['detail_2'].max_length,3000)
            self.assertEqual(form.document()['authorization_expires'],expires)
            self.assertIn('90 days from the endorsement date',form.cleaned_data['expected_body'])
            # Expiration is available without a signature or any other required details.
            preview,_=preview_response(self.user,{'kind':kind,'completed_date':written.isoformat(),'authorization_days':'90'})
            self.assertFalse(preview['valid'])
            self.assertEqual(preview['authorization_preview']['expires'],expires)
            row=next(row for row in catalog_response(self.user)['catalog'] if row['kind']==kind)
            self.assertFalse(row['needs_aircraft'])
            spec=next(field for field in row['fields'] if field['name']=='authorization_days')
            self.assertEqual((spec['initial'],spec['min_value'],spec['max_value']),(90,1,90))
            for days in ('',0,91):
                invalid=self.form(kind,authorization_days=days)
                self.assertFalse(invalid.is_valid());self.assertIn('authorization_days',invalid.errors)
            shorter=self.form(kind,completed_date=written.isoformat(),authorization_days=14)
            self.assertTrue(shorter.is_valid(),shorter.errors)
            self.assertEqual(shorter.document()['authorization_expires'],(written+timedelta(days=14)).isoformat())
            invitation=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        signed_time=start+timedelta(minutes=20)
        with patch('django.utils.timezone.now',return_value=signed_time):
            signed=invitation_form(invitation,{'strokes':[[[.1,.2],[.3,.4]]],
                'stroke_aspect_ratio':3,'signed_at':signed_time.isoformat(),'consent':True})
            self.assertTrue(signed.is_valid(),signed.errors)
            item=sign_endorsement(self.user,None,signed,invitation=invitation)
            payload=item.signed_data
            self.assertEqual(payload['body'],form.cleaned_data['expected_body'])
            self.assertEqual(payload['document']['completed_date'],written.isoformat())
            self.assertEqual(payload['document']['authorization_endorsement_date'],written.isoformat())
            self.assertEqual(payload['document']['authorization_expires'],expires)
            self.assertEqual(payload['signed_at'],signed_time.isoformat())
            self.assertEqual(payload['signing_audit']['server_received_at'],signed_time.isoformat())
            self.assertEqual(sign_endorsement(self.user,None,signed,invitation=invitation).pk,item.pk)
            self.assertTrue(endorsement_pdf(item).startswith(b'%PDF'))
        frozen=item.encrypted_data
        with patch('django.utils.timezone.now',return_value=signed_time+timedelta(days=100)):
            item.refresh_from_db()
            self.assertEqual(item.encrypted_data,frozen)
            self.assertEqual(item.signed_data['document']['authorization_expires'],expires)

    def test_class_b_airspace_expiration_uses_written_date_before_signature(self):
        self._assert_class_b_expiration('A12')

    def test_class_b_airport_expiration_uses_written_date_before_signature(self):
        self._assert_class_b_expiration('A13')

    def test_wrong_signer_qualification_is_rejected_and_non_cfi_has_no_recency_date(self):
        for kind in ('A63','A67','A84','A90'):
            form=self.form(kind,instructor_date_type='',instructor_end_date='')
            self.assertTrue(form.is_valid(),form.errors)
            wrong=self.form(kind,issuer_role='flight_instructor')
            self.assertFalse(wrong.is_valid());self.assertIn('issuer_role',wrong.errors)

    def test_training_invitation_signed_on_signer_device_without_a_flight_and_no_ipc_reminder(self):
        form=self.form('A59',issuer_role='ground_instructor',instructor_end_date='',instructor_date_type='')
        self.assertTrue(form.is_valid(),form.errors)
        invitation=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        self.assertIsNone(invitation.flight_id)
        review=invitation_form(invitation,details_only=True)
        self.assertTrue(review.is_valid(),review.errors)
        with patch('endorsement.verification.secrets.randbelow',return_value=123456):challenge=send_challenge(self.user,review)
        self.assertIn('your own device',mail.outbox[-1].body)
        signed=invitation_form(invitation,{'verification_id':str(challenge.pk),'verification_code':'123456',
            'strokes':[[[.1,.2],[.3,.4]]],'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':True})
        self.assertTrue(signed.is_valid(),signed.errors)
        item=sign_endorsement(self.user,None,signed,invitation=invitation)
        self.assertIsNone(item.flight_id);self.assertIsNone(item.flight_index)
        self.assertEqual(item.kind,'A59');self.assertFalse(Reminder.objects.exists())
        self.assertIn('I am the person',item.signed_data['signing_audit']['consent_text'])
        self.assertEqual(item.deliveries.count(),2)
        from .endorsement_pdf import endorsement_pdf
        self.assertTrue(endorsement_pdf(item).startswith(b'%PDF'))

    def test_no_flight_checklist_is_offered_or_silently_accepted(self):
        response=self.api.get('/api/mobile/endorsements/catalog/')
        self.assertNotIn('supporting_flights',response.data)
        self.client.force_login(self.user)
        response=self.client.get(reverse('endorsement_new'))
        self.assertNotContains(response,'Supporting Training Entries')
        form=self.form('A74',supporting_flights=[str(self.flight.pk)])
        self.assertFalse(form.is_valid())
        self.assertIn('Record lessons in the logbook.',str(form.non_field_errors()))
        self.assertFalse(EndorsementInvitation.objects.exists())

    def test_preview_uses_same_validation_and_primary_index_cannot_be_reassigned(self):
        data=self.data('LES',origin_flight_id=self.flight.pk)
        response=self.api.post('/api/mobile/endorsements/catalog/',data,format='json')
        self.assertTrue(response.data['valid'],response.data)
        self.assertIn('Lesson details',response.data['body'])
        self.client.force_login(self.user)
        web=self.client.post(reverse('endorsement_preview'),data=json.dumps(data),content_type='application/json')
        self.assertEqual(web.json()['body'],response.data['body'])
        data.update(flight_index='9999999')
        response=self.api.post('/api/mobile/endorsements/catalog/',data,format='json')
        self.assertFalse(response.data['valid']);self.assertIn('flight_index',response.data['errors'])

    def test_single_instructor_qualification_is_fixed_and_multiple_roles_remain_selectable(self):
        for kind in CATALOG:
            specs = [field for field in field_specs(kind) if field['name']=='issuer_role']
            if not specs:
                continue
            with self.subTest(kind=kind):
                spec = specs[0]
                form = EndorsementForm(user=self.user, initial={'kind':kind})
                field = form.fields['issuer_role']
                self.assertEqual(field.widget.is_hidden,len(spec['choices'])==1)
                self.assertEqual(list(field.choices),[tuple(choice) for choice in spec['choices']])
                self.assertNotIn('',[value for value,_ in field.choices])
        private = self.form('A37')
        self.assertTrue(private.is_valid(),private.errors)
        self.assertEqual(private.cleaned_data['issuer_role'],'flight_instructor')
        self.assertFalse(self.form('A37',issuer_role='ground_instructor').is_valid())
        for role in ('flight_instructor','ground_instructor'):
            form = self.form('A36',issuer_role=role)
            self.assertTrue(form.is_valid(),form.errors)

    def test_all_endorsement_dates_reject_tomorrow_and_training_dates_are_past_only(self):
        tomorrow = timezone.localdate()+timedelta(days=1)
        for kind in CATALOG:
            with self.subTest(kind=kind):
                form = self.form(kind,completed_date=tomorrow.isoformat())
                self.assertFalse(form.is_valid())
                self.assertIn('Choose today or an earlier date.',form.errors['completed_date'])
        for kind in ('A15','A16'):
            form = self.form(kind,detail_4=tomorrow.isoformat())
            self.assertFalse(form.is_valid())
            self.assertIn('Choose today or an earlier date.',form.errors['detail_4'])
            self.assertEqual(form.fields['detail_4'].widget.attrs['data-date-not-future'],'true')
        for kind in ('A10','A34'):
            self.assertTrue(self.form(kind).is_valid())
