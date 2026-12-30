from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(SECURE_SSL_REDIRECT=False)
class PublicProductPageTests(TestCase):
    def test_pages_are_public_and_link_to_real_account_flow(self):
        for name, heading in [('public_tour', 'No Memory Items. No Limitations.'), ('public_features', 'No Memory Items. No Limitations.'), ('public_pricing', 'No Memory Items. No Limitations.'), ('public_faq', 'Frequently Asked Questions')]:
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, heading)
                self.assertContains(response, 'public_pages.css')
                self.assertContains(response, reverse('account_signup'))
                self.assertIn('no credit card required', response.content.decode().lower())
                for destination in ('public_tour', 'public_features', 'public_pricing', 'public_faq'):
                    self.assertContains(response, reverse(destination))

    def test_public_pages_are_not_narrow_account_forms_for_signed_in_users(self):
        self.client.force_login(get_user_model().objects.create_user('tour-reader'))
        for name in ('public_tour', 'public_features', 'public_pricing', 'public_faq'):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '<main class="public-pages">', count=1)
            self.assertNotContains(response, 'account-auth-card')
            self.assertNotContains(response, 'page-breadcrumb')
        self.assertContains(self.client.get(reverse('profile')), 'page-breadcrumb')

    def test_prices_and_trial_match_reviewed_offer(self):
        response = self.client.get(reverse('public_pricing'))
        for text in ('$3', '$33', '$2.75', '30 days', 'No credit card required', 'USD'):
            self.assertContains(response, text)
        self.assertNotContains(response, 'One Logbook. Two Ways to Pay.')
        self.assertContains(response, '<h1>No Memory Items. No Limitations.</h1>')
        self.assertNotContains(response, '15 days')
        self.assertNotContains(response, '14-day')

    def test_getting_started_has_unlinked_store_placeholders(self):
        response = self.client.get(reverse('public_getting_started'))
        self.assertContains(response, '7. Download the Mobile App')
        self.assertContains(response, 'App Store — Coming Soon')
        self.assertContains(response, 'Google Play — Coming Soon')
        self.assertNotContains(response, 'apps.apple.com')
        self.assertNotContains(response, 'play.google.com/store')

    def test_tour_images_use_same_page_viewer_with_close_button(self):
        response = self.client.get(reverse('public_tour'))
        self.assertContains(response, 'id="tour-image-viewer"')
        self.assertContains(response, 'aria-label="Close Image"')
        self.assertContains(response, 'data-tour-expanded-image')
        self.assertNotRegex(response.content.decode(), r'<a[^>]*(?:data-tour-full-size|data-tour-native-link)[^>]*target=')

    def test_tour_has_real_paired_screenshots_and_mobile_availability(self):
        response = self.client.get(reverse('public_tour'))
        self.assertContains(response, 'Tailnumbers Are Blurred for Privacy in These Images.')
        self.assertContains(response, 'data-tour-theme="day"')
        self.assertContains(response, 'data-tour-theme="night"')
        self.assertContains(response, 'public_tour.js')
        self.assertContains(response, '>Route Map</button>')
        self.assertContains(response, '>Route Globe</button>')
        self.assertContains(response, '>Light</button>')
        self.assertContains(response, '>Dark</button>')
        self.assertNotContains(response, '>Day</button>')
        self.assertNotContains(response, '>Night</button>')
        self.assertContains(response, 'data-tour-motion')
        self.assertNotContains(response, 'data-tour-view="aircraft"')
        self.assertContains(response, 'aria-label="Mobile Screenshot Appearance"')
        for appearance in ('day', 'night'):
            self.assertContains(response, f'data-tour-mobile-theme="{appearance}"')
        for view in ('logbook', 'aircraft-totals', 'totals', 'statistics', 'iacra', 'routes', 'routes-globe', 'aircraft-detail', 'tailnumber-detail', 'flight-detail', 'endorsements'):
            self.assertContains(response, f'data-tour-view="{view}"')
        for platform in ('ios', 'android'):
            self.assertContains(response, f'data-tour-native="{platform}"')
        self.assertContains(response, 'Now Available for Android! iOS is coming soon.')
        self.assertNotContains(response, 'Always Synced')

    def test_simulated_endorsement_screens(self):
        from PIL import Image
        response = self.client.get(reverse('public_tour'))
        self.assertNotContains(response, 'Orville Wright')
        self.assertNotContains(response, 'Glenn Curtiss')
        self.assertNotContains(response, 'Android · Simulated example')
        self.assertNotContains(response, 'href="#endorsement-flows">Mobile Endorsements!</a>')
        self.assertContains(response, '<h2 id="endorsement-heading">Mobile Endorsements!</h2>')
        for label in ('A student can request a signature from an Instructor by email.', 'No request was sent or signed.'):
            self.assertContains(response, label)
        for step in ('student', 'form', 'sign'):
            self.assertContains(response, f'data-endorsement-step="{step}"', count=1)
            for theme in ('day', 'night'):
                path = Path(settings.BASE_DIR) / 'static' / 'img' / 'tour' / f'endorsement-{step}-{theme}.png'
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1080, 1920))
                    image.verify()

    def test_endorsement_demo_has_paired_wide_animations(self):
        from PIL import Image
        image_dir = Path(settings.BASE_DIR) / 'static' / 'img' / 'tour'
        for appearance in ('day', 'night'):
            with Image.open(image_dir / f'endorsements-{appearance}.gif') as image:
                self.assertEqual(image.size, (1440, 900))
                self.assertGreater(image.n_frames, 1)
                self.assertEqual(image.info['loop'], 0)

    def test_faq_uses_keyboard_accessible_details_and_preserves_limits(self):
        response = self.client.get(reverse('public_faq'))
        for topic in ('getting-started', 'imports', 'training', 'records'):
            self.assertContains(response, f'id="{topic}"')
        self.assertContains(response, '<summary>')
        self.assertContains(response, 'not signed or server-confirmed until syncing finishes')
        self.assertContains(response, 'We do not claim blanket FAA approval')

    def test_existing_landing_page_links_to_product_tour(self):
        response = self.client.get(reverse('index'))
        self.assertContains(response, reverse('public_tour'))
        self.assertContains(response, 'Take the Tour')

    def test_tour_screenshot_pairs_are_available(self):
        image_dir = Path(settings.BASE_DIR) / 'static' / 'img' / 'tour'
        for view in ('logbook', 'aircraft-totals', 'totals', 'statistics', 'iacra', 'routes', 'routes-globe', 'aircraft-detail', 'tailnumber-detail', 'flight-detail',
                     'ios-flight-detail', 'android-flight-detail', 'endorsements'):
            for appearance in ('day', 'night'):
                with self.subTest(view=view, appearance=appearance):
                    self.assertTrue((image_dir / f'{view}-{appearance}.webp').is_file())

    def test_faa_faq_links_guidance_and_distinguishes_support_from_approval(self):
        response = self.client.get(reverse('public_faq'))
        for reference in ('AC_120-78B_FAA_Web.pdf', 'AC_61-65K.pdf', 'ac_61-98e.pdf'):
            self.assertContains(response, reference)
        for detail in ('SHA-256', 'preserve the signed original', 'do not require formal FAA approval',
                       'does not independently verify FAA instructor qualifications',
                       'does not replace an operator’s approved system'):
            self.assertContains(response, detail)

    def test_tailnumber_route_animations_are_available_in_both_themes(self):
        image_dir = Path(settings.BASE_DIR) / 'static' / 'img' / 'tour'
        from PIL import Image
        for appearance in ('day', 'night'):
            with self.subTest(appearance=appearance):
                with Image.open(image_dir / f'tailnumber-detail-{appearance}.gif') as animation:
                    self.assertTrue(animation.is_animated)
                    self.assertGreaterEqual(animation.n_frames, 5)
                    self.assertEqual(animation.info['loop'], 0)

    def test_features_groups_available_tools_and_explains_mobile_limits(self):
        response = self.client.get(reverse('public_features'))
        for section in ('flight-logging', 'aircraft', 'totals-currency', 'maps-activity',
                        'training-records', 'instructor-tools', 'certificate-progress',
                        'imports', 'pdf-exports', 'mobile-offline', 'personal-settings',
                        'record-protection'):
            self.assertContains(response, f'id="{section}"')
        for wording in ('Mobile apps are in beta', 'Offline submissions are confirmed after syncing',
                        'FAR 141 pathways aren’t included', 'A planning aid, not a sign-off',
                        'Automatically compare your logbook with FAR 61', 'qualifying routes and landing counts'):
            self.assertContains(response, wording)
        self.assertContains(self.client.get(reverse('public_tour')), reverse('public_features'))

    def test_marketing_pages_use_the_shared_tagline(self):
        for name in ('index', 'public_tour', 'public_features', 'public_pricing'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'No Memory Items. No Limitations.', count=1)

    def test_mobile_access_and_included_sync_are_clear(self):
        for name in ('public_pricing', 'public_features', 'public_faq'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'free to download and use with your Direct2Logbook subscription')
                self.assertIn('no additional sync subscription', response.content.decode().lower())
                self.assertContains(response, '30-day free trial')

    def test_features_includes_logbook_and_prior_experience_tools(self):
        response = self.client.get(reverse('public_features'))
        for feature in ('FAA Form 8710-1', 'opening balances', 'cumulative category and class hours',
                        'Expand remarks and signed lesson details', 'FAA, IATA, and ICAO airport codes',
                        'reusable pilot signature'):
            self.assertContains(response, feature)

    def test_features_explains_backup_checks_and_reliability(self):
        response = self.client.get(reverse('public_features'))
        for detail in ('Security, Backups, and Reliability', 'Sensitive details and signatures are encrypted',
                       'Signed originals are preserved', 'stored off-site and checked regularly',
                       'monitor the app and backups', 'Download copies'):
            self.assertContains(response, detail)

    def test_faa_guidance_has_its_own_feature_card(self):
        response = self.client.get(reverse('public_features'))
        self.assertContains(response, 'id="faa-guidance" class="card public-feature-card public-feature-card-wide"')
        self.assertContains(response, 'FAA Guidance and Recordkeeping')
        self.assertContains(response, 'Read How We Apply FAA Guidance', count=1)
        for circular in ('AC 120-78B', 'AC 61-65K', 'AC 61-98E'):
            self.assertContains(response, circular)

    def test_faq_explains_trial_cancellation_and_data_access(self):
        response = self.client.get(reverse('public_faq'))
        for text in ('What Happens When My Free Trial Ends?', 'How Do I Cancel My Subscription?',
                     'Who Owns My Logbook and Training Records?', 'Can I Take My Records With Me If I Leave?',
                     'end of the current paid billing period', 'does not cancel a subscription',
                     'We do not sell or rent your logbook records', 'How Can I Get Help?',
                     'mailto:support@direct2logbook.com', 'mailto:admin@direct2logbook.com'):
            self.assertContains(response, text)
        self.assertContains(response, reverse('privacy_policy'))
        self.assertContains(response, 'id="billing"')
        self.assertContains(response, 'id="support"')

    def test_landing_uses_real_product_images_instead_of_device_mockups(self):
        response = self.client.get(reverse('index'))
        self.assertNotContains(response, 'customFadeInUp')
        self.assertNotContains(response, 'landing-carousel')
        for image in ('statistics-preview-day.webp', 'statistics-preview-night.webp'):
            self.assertContains(response, image)
        for image in ('devices-4.png', 'ipad-1.png', 'devices-4-2.png'):
            self.assertNotContains(response, image)

    def test_aircraft_totals_preview_is_only_on_the_tour(self):
        response = self.client.get(reverse('public_features'))
        self.assertNotContains(response, 'data-tour-gallery')
        self.assertNotContains(response, 'aircraft-totals-night.webp')
        self.assertContains(self.client.get(reverse('public_tour')), 'data-tour-view="aircraft-totals"')
