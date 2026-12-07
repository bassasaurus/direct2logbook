from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(SECURE_SSL_REDIRECT=False)
class LaunchDocumentsTests(TestCase):
    def test_terms_and_guide_are_public_and_dark_mode_can_render_without_script(self):
        for name, title in [('terms_of_service', 'Terms of Service'), ('public_getting_started', 'Getting Started')]:
            for appearance in ('light', 'dark'):
                with self.subTest(name=name, appearance=appearance):
                    response = self.client.get(reverse(name), {'appearance': appearance})
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, f'<h1>{title}</h1>')
                    self.assertContains(response, f'data-bs-theme="{appearance}"')
                    self.assertNotContains(response, 'page-breadcrumb')
                    self.assertContains(response, 'support@direct2logbook.com')

    def test_guide_explains_offline_boundaries_and_export(self):
        response = self.client.get(reverse('public_getting_started'))
        for text in ('30-day trial', 'not a synced flight', 'conflict', 'not signed until confirmed',
                     'Print PDF', 'does not cancel billing', 'Contact Support'):
            self.assertContains(response, text)

    def test_signup_and_footer_make_terms_discoverable(self):
        for name in ('account_signup', 'public_faq', 'public_getting_started'):
            response = self.client.get(reverse(name))
            self.assertContains(response, reverse('terms_of_service'))
        self.assertContains(self.client.get(reverse('public_faq')), reverse('public_getting_started'))

    def test_terms_do_not_claim_app_approval_or_remove_consumer_rights(self):
        response = self.client.get(reverse('terms_of_service'))
        for text in ('Your records remain yours', 'does not automatically become a paid subscription',
                     'until canceled', 'consumer law remain unchanged', 'Standard End User License Agreement'):
            self.assertContains(response, text)

    def test_mobile_terms_share_the_text_without_duplicate_site_navigation(self):
        response = self.client.get(reverse('mobile_terms_of_service'), {'appearance': 'dark'})
        self.assertContains(response, 'Using Direct2Logbook')
        self.assertContains(response, 'data-bs-theme="dark"')
        self.assertNotContains(response, 'Toggle navigation')
        self.assertContains(response, 'class="visually-hidden">Terms of Service')

    def test_terms_opens_in_a_modal_beside_privacy_on_signup_and_footer(self):
        for name in ('account_signup', 'public_getting_started'):
            response = self.client.get(reverse(name))
            self.assertContains(response, 'data-bs-target="#terms_of_service"')
            self.assertContains(response, 'id="terms_of_service"', count=1)
            self.assertContains(response, 'id="privacy_policy"', count=1)

    def test_footer_uses_current_x_branding(self):
        response = self.client.get(reverse('public_getting_started'))
        self.assertContains(response, 'https://x.com/direct2logbook')
        self.assertContains(response, 'bi-twitter-x')
        self.assertNotContains(response, 'fa-twitter')

    def test_reviewed_terms_limit_record_permission_and_require_authorized_signing(self):
        for name in ('terms_of_service', 'mobile_terms_of_service'):
            response = self.client.get(reverse(name))
            for text in ('solely to provide the service', 'records you are authorized to certify',
                         'verified the facts required for that endorsement',
                         'does not remove copies already delivered', 'notice will state the effective date'):
                self.assertContains(response, text)
            self.assertNotContains(response, 'training you performed or are authorized')
            self.assertNotContains(response, 'Blake Powell')

    def test_refund_policy_is_shared_without_a_deadline_or_automatic_refund(self):
        for name in ('terms_of_service', 'mobile_terms_of_service', 'public_faq'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                for text in ('reviewed case by case', 'no fixed request window',
                             'A refund is not guaranteed', 'does not automatically refund an earlier payment',
                             'refund rights required by applicable law remain unchanged'):
                    self.assertContains(response, text)
                self.assertNotContains(response, 'within seven days')
                self.assertNotContains(response, 'seven-day refund')

    def test_android_terms_reference_play_without_misrouting_website_billing(self):
        for name in ('terms_of_service', 'mobile_terms_of_service'):
            response = self.client.get(reverse(name))
            self.assertContains(response, 'https://play.google.com/intl/en-us/about/play-terms/index.html')
            self.assertContains(response, 'Google Play Terms of Service')
            self.assertContains(response, 'Subscriptions purchased on our website are managed through Direct2Logbook, not Google Play')
            self.assertNotContains(response, 'Google Standard EULA')
