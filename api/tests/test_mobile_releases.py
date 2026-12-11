from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import RequestFactory, override_settings
from rest_framework.test import APITestCase
from api.models import MobileRelease


@override_settings(SECURE_SSL_REDIRECT=False)
class MobileReleaseTests(APITestCase):
    url = '/api/mobile/releases/'

    def setUp(self):
        self.user = get_user_model().objects.create_user('release-reader')
        self.release = MobileRelease.objects.create(channel='google_play', version='0.32.0', build=70,
            download_url='https://play.google.com/store/apps/details?id=com.direct2lobook.mobile')
        self.client.force_authenticate(self.user)

    def check(self, **params):
        return self.client.get(self.url, {'channel':'google_play', 'version':'0.31.1', 'build':'61', **params})

    def test_only_published_available_releases_in_the_matching_channel_are_advertised(self):
        self.assertEqual(self.check().data, {'available':False})
        self.release.available = True
        self.release.save()
        response = self.check()
        self.assertTrue(response.data['available'])
        self.assertEqual(response.data['build'], 70)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(self.check(channel='testflight').data['available'])
        self.assertFalse(self.check(version='0.32.0', build='70').data['available'])
        self.assertFalse(self.check(version='0.33.0', build='71').data['available'])
        self.release.version = '0.31.1'
        self.release.save()
        self.assertTrue(self.check().data['available'])

    def test_read_only_authenticated_endpoint_and_invalid_inputs(self):
        self.assertEqual(self.client.post(self.url, {}).status_code, 405)
        for params in ({'channel':'adb'}, {'version':'bad'}, {'build':'-1'}, {'build':'NaN'}):
            self.assertEqual(self.check(**params).status_code, 400)
        self.client.force_authenticate(None)
        self.assertIn(self.check().status_code, (401,403))

    def test_model_and_endpoint_reject_untrusted_download_urls(self):
        for url in ('https://evil.example/app', 'http://play.google.com/app', 'https://play.google.com.evil.example/app', 'https://user:password@play.google.com/app'):
            self.release.download_url = url
            with self.assertRaises(ValidationError):
                self.release.full_clean()
            self.release.available = True
            self.release.save()
            self.assertFalse(self.check().data['available'])

    def test_configuration_is_superuser_only(self):
        model_admin = admin.site._registry[MobileRelease]
        request = RequestFactory().get('/admin/')
        self.user.is_staff = True
        request.user = self.user
        self.assertFalse(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.user.is_superuser = True
        self.assertTrue(model_admin.has_change_permission(request))

    def test_confirmed_beta_notice_is_only_available_to_active_verified_testers(self):
        from allauth.account.models import EmailAddress
        from django.utils import timezone
        from api.models import AndroidBetaTester, AndroidBetaPublication
        address = EmailAddress.objects.create(user=self.user, email='tester@example.com', verified=False)
        tester = AndroidBetaTester.objects.create(email=address.email, track='internal')
        publication = AndroidBetaPublication.objects.create(track='internal', version='0.32.1', build=71,
            download_url='https://play.google.com/apps/internaltest/4701642067587273040')
        self.assertFalse(self.check().data['available'])
        publication.published_at = timezone.now()
        publication.save()
        self.assertFalse(self.check().data['available'])
        address.verified = True
        address.save()
        self.assertTrue(self.check().data['available'])
        self.assertEqual(self.check().data['download_url'], publication.download_url)
        self.assertFalse(self.check(version='0.32.1', build='71').data['available'])
        tester.active = False
        tester.save()
        self.assertFalse(self.check().data['available'])

    def test_beta_notices_do_not_hide_a_newer_public_release(self):
        from allauth.account.models import EmailAddress
        from django.utils import timezone
        from api.models import AndroidBetaTester, AndroidBetaPublication
        EmailAddress.objects.create(user=self.user, email='tester@example.com', verified=True)
        AndroidBetaTester.objects.create(email='tester@example.com', track='closed')
        AndroidBetaPublication.objects.create(track='closed', version='0.32.0', build=69,
            download_url='https://play.google.com/apps/testing/com.direct2lobook.mobile', published_at=timezone.now())
        self.release.available = True
        self.release.save()
        self.assertEqual(self.check().data['build'], 70)
