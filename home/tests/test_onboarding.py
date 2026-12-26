from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from home.onboarding import setup_context, update_setup
from flights.models import Aircraft, Imported
from csv_app.models import CSVImportBatch


@override_settings(SECURE_SSL_REDIRECT=False)
class SetupChecklistTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='setup-owner')
        self.other = get_user_model().objects.create_user(username='setup-other')
        self.client.force_login(self.user)

    def context(self, **kwargs):
        self.user.refresh_from_db()
        return setup_context(self.user, has_aircraft=False, has_tailnumber=False, has_flight=False, **kwargs)

    def choose(self, path):
        response = self.client.post(reverse('update_setup'), {'action': 'choose', 'path': path})
        self.user.refresh_from_db()
        return response

    def test_new_account_sees_choices_without_popup(self):
        self.assertTrue(self.context()['visible'])
        self.user.profile.active = True
        self.user.profile.save()
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'How Would You Like to Start?')
        for label in ('Import a Logbook', 'Enter Previous Aircraft Totals', 'Start Fresh', 'Use Instructor Tools'):
            self.assertContains(response, label)
        self.assertNotContains(response, 'id="new_user_modal"')
        self.assertContains(response, 'Already have flight time? Enter previous aircraft totals without importing individual flights.')
        panel = response.content.decode().split('id="stats"', 1)[1].split('id="statistics"', 1)[0]
        self.assertIn(f'href="{reverse("imported_list")}"', panel)
        self.assertLess(panel.index('Previous Aircraft Totals'), panel.index('id="stat"'))

    def test_previous_totals_prompt_uses_only_the_current_accounts_balances(self):
        self.user.profile.active = True
        self.user.profile.save(update_fields=['active'])
        foreign_aircraft = Aircraft.objects.create(user=self.other, aircraft_type='C172')
        Imported.objects.create(user=self.other, aircraft_type=foreign_aircraft, total_time=1)
        self.assertTrue(self.client.get(reverse('home')).context['show_previous_totals_prompt'])
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        Imported.objects.create(user=self.user, aircraft_type=aircraft, total_time=1)
        response = self.client.get(reverse('home'))
        self.assertFalse(response.context['show_previous_totals_prompt'])
        self.assertNotContains(response, 'Already have flight time?')

    def test_each_choice_persists_and_only_updates_current_account(self):
        for path in ('fresh', 'import', 'balances', 'instructor'):
            response = self.choose(path)
            self.assertRedirects(response, reverse('home') + '#setup-checklist', fetch_redirect_response=False)
            self.assertEqual(self.context()['path'], path)
        self.other.profile.refresh_from_db()
        self.assertEqual(self.other.profile.setup_path, '')

    def test_dismissal_survives_login_and_can_be_restored(self):
        self.choose('fresh')
        self.client.post(reverse('update_setup'), {'action': 'dismiss'})
        self.assertFalse(self.context()['visible'])
        self.client.logout()
        self.client.force_login(self.user)
        self.assertFalse(self.context()['visible'])
        self.assertTrue(self.context(show=True)['visible'])
        self.client.post(reverse('update_setup'), {'action': 'restore'})
        self.assertTrue(self.context()['visible'])
        self.assertEqual(self.context()['path'], 'fresh')

    def test_invalid_choices_and_get_cannot_modify_preferences(self):
        self.assertEqual(self.choose('bad').status_code, 400)
        self.assertEqual(self.client.post(reverse('update_setup'), {'action': 'bad'}).status_code, 400)
        self.assertEqual(self.client.get(reverse('update_setup')).status_code, 405)
        self.assertEqual(self.context()['path'], '')

    def test_anonymous_and_csrf_protection(self):
        self.client.logout()
        self.assertEqual(self.choose('fresh').status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('update_setup'), {'action': 'dismiss'}).status_code, 403)

    def test_existing_account_is_not_forced_through_setup(self):
        self.assertFalse(setup_context(self.user, has_aircraft=True, has_tailnumber=True, has_flight=True)['visible'])
        self.assertTrue(setup_context(self.user, has_aircraft=True, has_tailnumber=True, has_flight=True, show=True)['visible'])

    def test_import_requires_completed_owned_batch(self):
        self.choose('import')
        batch = CSVImportBatch.objects.create(user=self.other, content='', row_count=1, status='completed')
        self.assertFalse(self.context()['complete'])
        batch.user = self.user
        batch.status = 'processing'
        batch.save()
        self.assertFalse(self.context()['complete'])
        batch.status = 'completed'
        batch.save()
        self.assertTrue(self.context()['complete'])

    def test_previous_totals_use_owned_records(self):
        self.choose('balances')
        aircraft = Aircraft.objects.create(user=self.other, aircraft_type='C172')
        Imported.objects.create(user=self.other, aircraft_type=aircraft, total_time=1)
        self.assertFalse(self.context()['steps'][1]['done'])
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        Imported.objects.create(user=self.user, aircraft_type=aircraft, total_time=1)
        context = setup_context(self.user, has_aircraft=True, has_tailnumber=False, has_flight=False)
        self.assertTrue(context['complete'])

    def test_simulator_path_does_not_require_registration(self):
        self.choose('fresh')
        context = setup_context(self.user, has_aircraft=True, has_tailnumber=False, has_flight=True)
        self.assertTrue(context['complete'])
        self.assertTrue(context['steps'][1]['optional'])

    def test_instructor_path_does_not_enable_features_implicitly(self):
        self.choose('instructor')
        self.assertFalse(self.context()['steps'][0]['done'])
        self.assertEqual(self.context()['steps'][1]['url'], reverse('settings') + '#cfi-features-heading')

    def test_impersonation_cannot_change_setup(self):
        from django.test import RequestFactory
        request = RequestFactory().post('/', {'action': 'dismiss'})
        request.user = self.user
        request.user.is_impersonate = True
        self.assertEqual(update_setup(request).status_code, 403)
        self.assertFalse(self.user.profile.setup_dismissed)

    def test_defaults_step_order_and_skip_do_not_change_actual_defaults(self):
        self.choose('fresh')
        steps = self.context()['steps']
        self.assertEqual([step['label'] for step in steps], [
            'Add an Aircraft Type', 'Add a Registration', 'Set Flight Defaults',
            'Log Your First Flight or Simulator Session', 'Download the Mobile App'])
        self.assertTrue(steps[2]['optional'])
        self.assertFalse(steps[2]['done'])
        self.user.profile.default_operating_rule = '91'
        self.user.profile.save(update_fields=['default_operating_rule'])
        self.client.post(reverse('update_setup'), {'action': 'skip_defaults'})
        step = self.context()['steps'][2]
        self.assertTrue(step['skipped'])
        self.assertTrue(step['done'])
        self.assertEqual(self.user.profile.default_operating_rule, '91')
        self.other.profile.refresh_from_db()
        self.assertEqual(self.other.profile.setup_defaults_status, '')

    def test_setup_defaults_save_returns_to_checklist_and_prefills_new_flight(self):
        self.choose('fresh')
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        response = self.client.post(reverse('settings') + '?setup=1', {
            'section': 'defaults', 'aircraft': aircraft.pk, 'operating_rule': '91',
            'default_pic': 'on', 'default_cross_country': 'on',
        })
        self.assertRedirects(response, reverse('home') + '#setup-checklist', fetch_redirect_response=False)
        self.assertEqual(self.context()['steps'][2]['done'], True)
        self.assertEqual(self.user.profile.setup_defaults_status, 'saved')
        aircraft.refresh_from_db()
        self.assertTrue(aircraft.is_default)
        self.assertEqual(aircraft.default_crew_role, 'PIC')
        self.assertTrue(aircraft.default_cross_country)
        self.user.profile.active = True
        self.user.profile.save()
        response = self.client.get(reverse('flight_create'))
        self.assertEqual(response.context['form'].initial['aircraft_type'], aircraft.pk)
        self.assertTrue(response.context['form'].initial['pilot_in_command'])
        self.assertTrue(response.context['form'].initial['cross_country'])
        self.assertEqual(response.context['form'].initial['operating_rule'], '91')

    def test_invalid_defaults_do_not_complete_step(self):
        self.choose('fresh')
        response = self.client.post(reverse('settings') + '?setup=1', {
            'section': 'defaults', 'operating_rule': 'invalid',
        })
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Skip for Now', status_code=400)
        self.assertFalse(self.context()['steps'][2]['done'])

    def test_skipped_defaults_can_be_saved_later_and_remain_optional(self):
        self.choose('fresh')
        self.client.post(reverse('update_setup'), {'action': 'skip_defaults'})
        response = self.client.get(reverse('settings') + '?setup=1')
        self.assertContains(response, 'Save and Continue')
        self.assertContains(response, 'Skip for Now')
        response = self.client.post(reverse('settings') + '?setup=1', {'section': 'defaults'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.context()['steps'][2]['skipped'], False)
        self.assertEqual(self.user.profile.setup_defaults_status, 'saved')

    def test_mobile_download_is_last_optional_and_not_linked_before_release(self):
        for path in ('fresh', 'balances', 'import', 'instructor'):
            self.choose(path)
            step = self.context()['steps'][-1]
            self.assertEqual(step['label'], 'Download the Mobile App')
            self.assertTrue(step['coming_soon'])
            self.assertTrue(step['optional'])
            self.assertEqual(step['url'], '')
