import re
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


@override_settings(SECURE_SSL_REDIRECT=False)
class LogoutSecurityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('logout_security')
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def test_get_and_unprotected_post_do_not_log_out(self):
        self.assertEqual(self.client.get(reverse('account_logout')).status_code, 200)
        self.assertIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.post(reverse('account_logout')).status_code, 403)
        self.assertIn('_auth_user_id', self.client.session)

    def test_navbar_submits_csrf_protected_logout_in_one_action(self):
        page = self.client.get(reverse('profile'))
        html = page.content.decode()
        self.assertIn(f'<form method="post" action="{reverse("account_logout")}">', html)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
        response = self.client.post(reverse('account_logout'), {'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)
