from django.test import TestCase, override_settings
from django.urls import reverse
from endorsement import test_endorsements as fixtures


@override_settings(SECURE_SSL_REDIRECT=False)
class FlightIndexTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp

    def test_detail_uses_number_without_index_label_and_places_rule_under_registration(self):
        import re
        from django.utils.html import strip_tags
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.flight.operating_rule = '121'
        self.flight.save(update_fields=['operating_rule'])
        self.client.force_login(self.user)
        detail = self.client.get(reverse('flight_detail', args=[self.flight.pk]))
        self.assertContains(detail, 'data-route-view="map" aria-pressed="true"')
        self.assertContains(detail, 'data-route-view="globe" aria-pressed="false"')
        self.assertContains(detail, 'data-map-card-height')
        self.assertContains(detail, 'id="route-map-distance"', count=1)
        self.assertContains(detail, 'id="route-mileage-value"', count=1)
        header = detail.content.decode().split('<header', 1)[1].split('</header>', 1)[0]
        number = re.search(r'data-flight-index>(.*?)</div>', header, re.S)
        self.assertEqual(strip_tags(number.group(1)).strip(), str(self.flight.logbook_number))
        self.assertIn('data-operating-rule>FAR 121</div>', header)
        self.assertLess(header.index(str(self.flight.registration)), header.index('data-operating-rule'))
        self.assertNotContains(detail, '>Operating Rule</dt>')
        logbook = self.client.get(reverse('flight_list'))
        self.assertContains(logbook, 'data-operating-rule>FAR 121</div>')

    def test_rule_label_preserves_historical_rules_and_omits_missing_and_simulator_rules(self):
        from django.template.loader import render_to_string
        from types import SimpleNamespace
        flight = SimpleNamespace(simulator=False, operating_rule='', legacy_operating_rules=['91', '135'])
        label = render_to_string('flights/operating_rule_label.html', {'flight': flight})
        self.assertIn('Historical: FAR 91 / FAR 135', label)
        flight.legacy_operating_rules = []
        self.assertEqual(render_to_string('flights/operating_rule_label.html', {'flight': flight}).strip(), '')
        flight.simulator = True
        flight.operating_rule = '121'
        self.assertEqual(render_to_string('flights/operating_rule_label.html', {'flight': flight}).strip(), '')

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
        self.assertContains(response, '''$("#logbook").tableHeadFixer({'left' : 1, 'head' : false})''')
        self.assertNotContains(response, '''$("#logbook").tableHeadFixer({'left' : 2''')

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

    def test_same_date_sorts_by_descending_account_index_across_web_and_api_pages(self):
        from datetime import timedelta
        from unittest.mock import patch
        from flights.models import Flight
        from flights.views import FlightList
        from rest_framework.pagination import PageNumberPagination
        from rest_framework.test import APIClient

        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        # Explicit PKs deliberately disagree with the assigned account indexes.
        first, second, older = Flight.objects.bulk_create([
            Flight(pk=pk, user=self.user, aircraft_type=self.aircraft, registration=self.tail,
                   date=day, route='IAH-HOU', duration='1.0', operating_rule='91', pilot_in_command=True)
            for pk, day in [(9000001, self.day), (8000001, self.day), (7000001, self.day - timedelta(days=1))]
        ])
        self.assertGreater(first.pk, second.pk)
        self.assertLess(first.logbook_number, second.logbook_number)
        expected = [second.logbook_number, first.logbook_number, self.flight.logbook_number, older.logbook_number]
        self.client.force_login(self.user)
        web_numbers = []
        with patch.object(FlightList, 'paginate_by', 2):
            for page in (1, 2):
                response = self.client.get(reverse('flight_list'), {'page': page})
                self.assertEqual(response.status_code, 200)
                web_numbers.extend(row.logbook_number for row in response.context['page_flights'])
        self.assertEqual(web_numbers, expected)
        client = APIClient()
        client.force_authenticate(self.user)
        api_numbers = []
        with patch.object(PageNumberPagination, 'page_size', 2):
            for page in (1, 2):
                response = client.get('/api/flights/', {'page': page})
                self.assertEqual(response.status_code, 200)
                api_numbers.extend(row['logbook_number'] for row in response.data['results'])
        self.assertEqual(api_numbers, expected)
