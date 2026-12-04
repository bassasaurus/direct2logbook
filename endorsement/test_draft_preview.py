"""Partial previews show all wording without making incomplete details signable."""
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from endorsement import test_catalog as fixtures
from .catalog import CATALOG
from .catalog_api import preview_response
from .draft_preview import draft_preview
from .endorsements import EndorsementForm


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],SIGNATURE_ENCRYPTION_KEY_FILE='')
class DraftPreviewTests(TestCase):
    setUp=fixtures.CatalogTests.setUp
    payload=fixtures.CatalogTests.payload
    data=fixtures.CatalogTests.data
    form=fixtures.CatalogTests.form

    def test_every_catalog_definition_has_a_complete_initial_placeholder_preview(self):
        for kind in CATALOG:
            with self.subTest(kind=kind):
                form=EndorsementForm(user=self.user,flight=self.flight if kind=='LES' else None,
                    initial={'kind':kind},details_only=True)
                draft=draft_preview(form)
                self.assertGreater(len(draft['body']),40,draft)
                self.assertNotIn('{',draft['body'])
                self.assertNotIn('}',draft['body'])
                self.assertIn('[Instructor Signature]',draft['credentials'])

    def test_each_entered_value_replaces_only_its_placeholder_before_form_is_valid(self):
        data={'kind':'A03'}
        preview,_=preview_response(self.user,data)
        self.assertFalse(preview['valid'])
        self.assertIn('[Pilot Name]',preview['preview_body'])
        self.assertIn('[Aircraft Make and Model]',preview['preview_body'])
        self.assertEqual(preview['body'],'')
        self.assertIsNone(preview['document'])
        data.update(pilot_name='Jamie Student')
        preview,_=preview_response(self.user,data)
        self.assertIn('Jamie Student',preview['preview_body'])
        self.assertNotIn('[Pilot Name]',preview['preview_body'])
        self.assertIn('[Aircraft Make and Model]',preview['preview_body'])
        data.update(aircraft_model='C172',completed_date=self.day.isoformat(),instructor_name='Casey Instructor')
        preview,_=preview_response(self.user,data)
        self.assertIn('C172',preview['preview_body'])
        self.assertNotIn('[Aircraft Make and Model]',preview['preview_body'])
        self.assertIn('Casey Instructor',preview['preview_credentials'])
        self.assertIn('[Instructor Certificate Number]',preview['preview_credentials'])
        self.assertFalse(preview['valid'])
        self.assertEqual(preview['body'],'')

    def test_invalid_dates_stay_placeholders_and_do_not_generate_fake_expiration(self):
        preview,_=preview_response(self.user,{'kind':'A12','completed_date':'invalid','authorization_days':'90'})
        self.assertIn('[Endorsement Date]',preview['preview_body'])
        self.assertIn('[Expiration Date]',preview['preview_body'])
        self.assertFalse(preview['valid'])

    def test_complete_preview_matches_the_exact_signed_wording_for_every_definition(self):
        for kind in CATALOG:
            with self.subTest(kind=kind):
                form=self.form(kind)
                self.assertTrue(form.is_valid(),form.errors)
                self.assertEqual(draft_preview(form)['body'],form.cleaned_data['expected_body'])

    def test_initial_web_page_includes_preview_before_javascript_runs(self):
        self.client.force_login(self.user)
        page=self.client.get(reverse('endorsement_new')+'?kind=A03')
        self.assertContains(page,'[Aircraft Make and Model]')
        self.assertContains(page,'Instructor details will be completed before signing.')
        self.assertNotContains(page,'Complete the details above to review')
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        issuing=self.client.get(reverse('endorsement_new')+'?kind=A03&issuing_instructor=1')
        self.assertContains(issuing,'[Instructor Signature]')

    def test_partial_preview_does_not_create_an_invitation_or_allow_submission(self):
        from .models import EndorsementInvitation
        self.client.force_login(self.user)
        response=self.client.post(reverse('endorsement_new'),{'kind':'A03','pilot_name':'Jamie Student'})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Jamie Student')
        self.assertContains(response,'[Aircraft Make and Model]')
        self.assertFalse(EndorsementInvitation.objects.exists())

    def test_every_definition_handles_a_bound_form_with_missing_values(self):
        for kind in CATALOG:
            with self.subTest(kind=kind):
                form=EndorsementForm({'kind':kind},user=self.user,
                    flight=self.flight if kind=='LES' else None,details_only=True)
                self.assertFalse(form.is_valid())
                draft=draft_preview(form)
                self.assertGreater(len(draft['body']),40)
                self.assertNotIn('{',draft['body'])

    def test_inactive_conditional_authorizations_do_not_invent_an_expiry(self):
        for kind,row in CATALOG.items():
            rule=row.get('authorization_when')
            if not rule:
                continue
            with self.subTest(kind=kind):
                form=EndorsementForm(self.data(kind,pilot_name='',**{rule['field']:''}),
                    user=self.user,details_only=True)
                self.assertFalse(form.is_valid())
                self.assertNotIn('Authorization duration:',draft_preview(form)['body'])


    def test_blank_optional_fields_never_become_placeholders_or_optional_clauses(self):
        for kind, changes, omitted in [
            ('A03', {'pilot_certificate': ''}, ['[Student Pilot Certificate Number]']),
            ('A14', {'detail_2': ''}, ['[Document Number', 'Document Number']),
            ('A76', {'detail_2': ''}, ['[Conditions and Limitations', 'Limitations:']),
        ]:
            with self.subTest(kind=kind):
                form = self.form(kind, **changes)
                self.assertTrue(form.is_valid(), form.errors)
                draft = draft_preview(form)
                self.assertEqual(draft['body'], form.cleaned_data['expected_body'])
                for text in omitted:
                    self.assertNotIn(text, draft['body'])
                # Incomplete required values still get placeholders; optional
                # blanks stay blank before the whole form is valid too.
                data = self.data(kind, **changes, pilot_name='')
                form = EndorsementForm(data, user=self.user, details_only=True)
                self.assertFalse(form.is_valid())
                draft = draft_preview(form)
                self.assertIn('[Pilot Name]', draft['body'])
                for text in omitted:
                    self.assertNotIn(text, draft['body'])
