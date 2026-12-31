"""Account layouts must keep the real allauth fields and security controls."""
from html.parser import HTMLParser
from unittest.mock import patch

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


class AccountMarkup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.fields, self.labels, self.cards = {}, set(), []
        self.hidden_labels = set()
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('name'):
            self.fields[attrs['name']] = attrs
        if tag == 'label' and attrs.get('for'):
            self.labels.add(attrs['for'])
            if 'visually-hidden' in attrs.get('class', '').split():
                self.hidden_labels.add(attrs['for'])
        if 'account-auth-card' in attrs.get('class', '').split():
            self.cards.append(attrs)


@override_settings(SECURE_SSL_REDIRECT=False, ACCOUNT_RATE_LIMITS={},
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccountPresentationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            'account-layout', email='layout@example.com', password='original-password')
        self.email = EmailAddress.objects.create(user=self.user, email=self.user.email, primary=True, verified=True)

    def page(self, name, expected_status=200, **kwargs):
        response = self.client.get(reverse(name, kwargs=kwargs or None))
        self.assertEqual(response.status_code, expected_status)
        markup = AccountMarkup(response.content.decode())
        self.assertEqual(len(markup.cards), 1, 'Exactly one account card in either authentication state')
        self.assertIn('account-form-width', markup.cards[0]['class'])
        return response, markup

    def assert_fields(self, markup, names):
        self.assertIn('csrfmiddlewaretoken', markup.fields)
        for name in names:
            self.assertIn(name, markup.fields)
            field = markup.fields[name]
            self.assertIn('form-control', field.get('class', ''))
            self.assertIn(field['id'], markup.labels)
            self.assertIn(field['id'], markup.hidden_labels)
            self.assertTrue(field.get('placeholder'))

    def test_sign_in_keeps_session_refresh_and_redirect(self):
        response = self.client.get(reverse('account_login') + '?next=/training/')
        markup = AccountMarkup(response.content.decode())
        self.assertEqual(len(markup.cards), 1)
        self.assert_fields(markup, ['login', 'password'])
        self.assertEqual(markup.fields['next']['value'], '/training/')
        self.assertContains(response, 'data-session-token-url=')
        self.assertContains(response, 'login_session.js')
        self.assertContains(response, reverse('account_reset_password'), count=1)
        self.assertNotContains(response, 'Continue to Your Logbook.')

    def test_create_account_renders_every_configured_field(self):
        response, markup = self.page('account_signup')
        for field in response.context['form']:
            if not field.is_hidden and field.name != 'captcha':
                self.assert_fields(markup, [field.name])
        self.assertContains(response, 'Create Account')

    def test_account_flow_uses_personal_photo_cover_without_changing_form_controls(self):
        from pathlib import Path
        from django.conf import settings
        from PIL import Image
        for name in ('account_login', 'account_signup', 'account_reset_password',
                     'account_email_verification_sent'):
            response, _ = self.page(name)
            self.assertContains(response, 'account-cover-layout', count=1)
            self.assertContains(response, 'data-account-cover', count=1)
            self.assertContains(response, 'account_cover.js?v=10-photos')
            self.assertContains(response, 'account_cover.css?v=20261220-password-controls')
            self.assertContains(response, f'data-cover-page="{name}"')
            self.assertNotContains(response, 'cover-31.webp')
        cover_dir = Path(settings.BASE_DIR) / 'static/img/account-covers'
        self.assertEqual({path.name for path in cover_dir.glob('*.webp')},
                         {f'cover-{number}.webp' for number in range(32, 42)})
        for number in range(32, 42):
            with Image.open(Path(settings.BASE_DIR) / f'static/img/account-covers/cover-{number}.webp') as image:
                self.assertFalse(image.getexif())

    def test_invalid_signup_keeps_values_and_errors(self):
        response = self.client.post(reverse('account_signup'), {
            'first_name': 'Test', 'last_name': 'Pilot', 'email': 'invalid',
            'password1': 'short', 'password2': 'different',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertContains(response, 'errorlist')
        self.assertContains(response, 'value="Test"')
        self.assertFalse(get_user_model().objects.filter(first_name='Test').exists())

    @override_settings(DEBUG=False)
    def test_signup_keeps_the_production_captcha(self):
        response, _ = self.page('account_signup')
        self.assertIn('captcha', response.context['form'].fields)
        self.assertContains(response, 'g-recaptcha')

    def test_failed_login_still_displays_errors(self):
        response = self.client.post(reverse('account_login'), {
            'login': self.user.email, 'password': 'incorrect-password',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertContains(response, 'errorlist nonfield')

    def test_reset_request_and_completion_are_visible_in_both_states(self):
        for signed_in in (False, True):
            if signed_in:
                self.client.force_login(self.user)
            response, markup = self.page('account_reset_password')
            self.assert_fields(markup, ['email'])
            self.assertContains(response, 'Send Reset Link')
            self.assertNotContains(response, 'Enter your email to request')
            response, _ = self.page('account_password_reset_done')
            self.assertContains(response, 'If an account exists')
            response, _ = self.page('account_reset_password_from_key_done')
            self.assertContains(response, 'Password Changed')

    def test_bad_reset_link_has_recovery_action(self):
        response, _ = self.page('account_reset_password_from_key', uidb36='bad', key='invalid')
        self.assertContains(response, 'Request a New Reset Link')

    @override_settings(ACCOUNT_CONFIRM_EMAIL_ON_GET=False)
    # allauth regenerates the timestamped HMAC when the form renders its action.
    @patch('django.core.signing.time.time', return_value=1796688000)
    def test_verification_confirmation_form_retains_post_and_csrf(self, _clock):
        self.email.verified = False
        self.email.save(update_fields=['verified'])
        key = EmailConfirmationHMAC(self.email).key
        response, markup = self.page('account_confirm_email', key=key)
        self.assertIn('csrfmiddlewaretoken', markup.fields)
        self.assertContains(response, reverse('account_confirm_email', args=[key]))
        self.email.refresh_from_db()
        self.assertFalse(self.email.verified)
        self.assertEqual(Client(enforce_csrf_checks=True).post(
            reverse('account_confirm_email', args=[key])).status_code, 403)

    def test_signed_in_security_pages_share_the_card_and_post_controls(self):
        self.client.force_login(self.user)
        for name in ('account_change_password', 'account_email', 'socialaccount_connections', 'account_logout'):
            with self.subTest(name=name):
                _, markup = self.page(name)
                self.assertIn('csrfmiddlewaretoken', markup.fields)
        response, markup = self.page('account_change_password')
        self.assert_fields(markup, ['oldpassword', 'password1', 'password2'])
        self.assertNotContains(response, 'Confirm your current password and choose a new one.')

    def test_set_password_keeps_every_field(self):
        self.user.set_unusable_password()
        self.user.save(update_fields=['password'])
        self.client.force_login(self.user)
        response, markup = self.page('account_set_password')
        for field in response.context['form']:
            if not field.is_hidden:
                self.assert_fields(markup, [field.name])

    def test_notice_and_social_error_pages_have_one_visible_card(self):
        for name in ('account_email_verification_sent', 'socialaccount_login_cancelled', 'socialaccount_login_error'):
            with self.subTest(name=name):
                self.page(name, expected_status=401 if name == 'socialaccount_login_error' else 200)
