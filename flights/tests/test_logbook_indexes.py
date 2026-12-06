from django.test import TestCase, override_settings
from django.urls import reverse
from endorsement import test_endorsements as fixtures


@override_settings(SECURE_SSL_REDIRECT=False)
class FlightIndexTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp

    def test_logbook_places_numeric_index_below_date_without_separate_column(self):
        self.user.profile.free_access=True;self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        response=self.client.get(reverse('flight_list'))
        self.assertContains(response,f'Index {self.flight.logbook_number}')
        self.assertNotContains(response,'>Index</th>')
        text=response.content.decode()
        self.assertLess(text.index('logbook-detail-link'),text.index(f'Index {self.flight.logbook_number}'))
        self.assertNotContains(response, '>Sim</th>')
        self.assertNotContains(response, '>Remarks</th>')

    def test_index_lookup_opens_owned_flight_and_never_another_accounts_flight(self):
        self.user.profile.free_access=True;self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        response=self.client.get(reverse('flight_list'),{'flight_index':str(self.flight.logbook_number)})
        self.assertRedirects(response,reverse('flight_detail',args=[self.flight.pk]),fetch_redirect_response=False)
        self.other.profile.free_access=True;self.other.profile.save(update_fields=['free_access'])
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse('flight_list'),{'flight_index':str(self.flight.logbook_number)}),'No flights found.')
        for value in ['not-a-number','9'*100]:
            self.assertContains(self.client.get(reverse('flight_list'),{'flight_index':value}),'No flights found.')
