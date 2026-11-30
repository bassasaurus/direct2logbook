import base64
from io import BytesIO
from PIL import Image
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from profile.models import Profile
from profile.tests.signature_fixtures import save_signature

TEST_SIGNATURE_KEY = "c2lnbmF0dXJlLXRlc3Qta2V5LW9ubHktMzItYnl0ZXM="


def image(color):
    output = BytesIO()
    Image.new('RGB', (2, 2), color=color).save(output, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()


@override_settings(SECURE_SSL_REDIRECT=False, SIGNATURE_ENCRYPTION_KEYS=[TEST_SIGNATURE_KEY])
class SignatureUpdateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('signature-web-owner')
        self.other = get_user_model().objects.create_user('signature-web-other')
        self.user.profile.free_access = True; self.user.profile.save()
        self.signature = save_signature(self.user, image('black'))
        self.foreign = save_signature(self.other, image('white'))
        self.client.force_login(self.user)

    def test_profile_update_link_opens_own_existing_signature_editor(self):
        profile = self.client.get(reverse('profile'))
        self.assertContains(profile, 'Update Signature')
        self.assertContains(profile, reverse('signature_update'))
        self.assertNotContains(profile, 'Delete Signature')
        response = self.client.get(reverse('signature_update'))
        self.assertEqual(response.context['form'].instance.pk, self.signature.pk)
        self.assertContains(response, 'data-submit-feedback="update"')
        self.assertEqual(response.context['current_signature'], image('black'))
        html = response.content.decode()
        self.assertLess(html.index('Current Signature'), html.index('name="signature"'))

    def test_save_updates_same_record_and_cannot_change_owner(self):
        replacement = image('red')
        response = self.client.post(reverse('signature_update'), {'signature': replacement, 'user': self.other.pk})
        self.assertRedirects(response, reverse('profile'))
        self.signature.refresh_from_db(); self.foreign.refresh_from_db()
        self.assertEqual(self.signature.rendered_signature, replacement)
        self.assertEqual(self.signature.user_id, self.user.pk)
        self.assertEqual(self.foreign.rendered_signature, image('white'))
        self.assertEqual(Profile.objects.filter(user=self.user).count(), 1)

    def test_invalid_or_anonymous_updates_do_not_change_signature(self):
        response = self.client.post(reverse('signature_update'), {'signature': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['current_signature'], image('black'))
        self.signature.refresh_from_db()
        self.assertEqual(self.signature.rendered_signature, image('black'))
        self.client.logout()
        self.assertEqual(self.client.post(reverse('signature_update'), {'signature': image('red')}).status_code, 302)

    def test_removing_signature_keeps_profile_account_and_other_users_signature(self):
        original_pk = self.user.profile.pk
        response = self.client.post(reverse('signature_delete', args=[original_pk]), {'post':'yes'})
        self.assertEqual(response.status_code,302)
        saved = Profile.objects.get(pk=original_pk)
        self.assertEqual(saved.user_id,self.user.pk)
        self.assertEqual(saved.encrypted_signature,'')
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.rendered_signature,image('white'))

    def test_signature_save_preserves_concurrent_profile_and_billing_changes(self):
        from profile.signature_forms import SignatureForm
        stale = Profile.objects.get(user=self.user)
        form = SignatureForm({'signature':image('red')},instance=stale)
        self.assertTrue(form.is_valid(),form.errors)
        Profile.objects.filter(pk=stale.pk).update(company='Concurrent Update',active=True)
        form.save()
        fresh = Profile.objects.get(pk=stale.pk)
        self.assertEqual(fresh.company,'Concurrent Update')
        self.assertTrue(fresh.active)
        self.assertEqual(fresh.rendered_signature,image('red'))
