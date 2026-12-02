from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class PageAssetTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('asset-owner'))
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)

    def test_ordinary_pages_do_not_load_form_or_signature_libraries(self):
        for name in ('home', 'settings', 'flight_list'):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                for asset in ('signature_pad@', 'jquery-ui.min.js', 'jquery.formset.js', 'sweetalert2@'):
                    self.assertNotContains(response, asset)
        self.assertNotContains(self.client.get(reverse('settings')), 'tableHeadFixer.js')

    def test_signature_library_precedes_the_drawing_widget_and_loads_only_once(self):
        response = self.client.get(reverse('signature_create'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'signature_pad@5.0.4', count=1)
        content = response.content.decode()
        self.assertLess(content.index('signature_pad@5.0.4'), content.index('signature_strokes.js'))

    def test_flight_form_keeps_its_formset_and_home_keeps_its_table_helpers(self):
        response = self.client.get(reverse('flight_create'))
        self.assertContains(response, 'jquery.formset.js', count=1)
        self.assertLess(response.content.index(b'jquery.formset.js'), response.content.index(b".formset({"))
        home = self.client.get(reverse('home'))
        self.assertContains(home, 'tableHeadFixer.js', count=1)
        self.assertContains(home, 'table_interactions.js', count=1)

    def test_legacy_calendar_still_loads_its_dependency_before_initialization(self):
        response = self.client.get(reverse('manage_reminders'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('jquery-ui.min.js', content)
        self.assertLess(content.index('jquery-ui.min.js'), content.index('.datepicker('))
