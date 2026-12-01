from django.http import HttpResponse
from django.middleware.security import SecurityMiddleware
from django.test import RequestFactory, SimpleTestCase, override_settings


class HSTSHeaderTests(SimpleTestCase):
    @override_settings(SECURE_HSTS_SECONDS=300, SECURE_HSTS_INCLUDE_SUBDOMAINS=False,
                       SECURE_HSTS_PRELOAD=False,
                       SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'))
    def test_https_at_trusted_proxy_receives_initial_hsts_policy(self):
        request = RequestFactory().get('/', HTTP_X_FORWARDED_PROTO='https')
        response = SecurityMiddleware(lambda request: HttpResponse()).process_response(request, HttpResponse())
        self.assertEqual(response['Strict-Transport-Security'], 'max-age=300')

    @override_settings(SECURE_HSTS_SECONDS=0)
    def test_local_development_does_not_pin_https(self):
        request = RequestFactory().get('/', secure=True)
        response = SecurityMiddleware(lambda request: HttpResponse()).process_response(request, HttpResponse())
        self.assertNotIn('Strict-Transport-Security', response)
