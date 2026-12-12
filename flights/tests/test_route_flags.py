from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from flights.route_flags import flight_route_flags


class RouteFlagTests(SimpleTestCase):
    def render(self, airports):
        resolution = [{'code': code, 'airport': SimpleNamespace(country=country, state=state)
                       if country is not None else None} for code, country, state in airports]
        with patch('flights.route_flags.flight_resolution', return_value=resolution):
            return flight_route_flags(SimpleNamespace())

    def test_airports_keep_order_and_country_flags(self):
        rows = self.render([('IAH', 'United States', 'TX'), ('YYC', 'Canada', 'AB'),
                            ('IAH', 'United States', 'TX')])
        self.assertEqual([row['code'] for row in rows], ['IAH', 'YYC', 'IAH'])
        self.assertEqual([row['flag'] for row in rows],
                         ['images/flags/us.svg', 'images/flags/ca.svg', 'images/flags/us.svg'])

    def test_puerto_rico_uses_territory_flag_for_both_reference_formats(self):
        rows = self.render([('TJSJ', 'Puerto Rico', ''), ('SJU', 'United States', 'PR')])
        self.assertEqual([row['flag'] for row in rows], ['images/flags/pr.svg'] * 2)
        self.assertEqual([row['country'] for row in rows], ['Puerto Rico'] * 2)

    def test_domestic_route_shows_a_flag_for_every_airport_without_changing_codes(self):
        rows = self.render([('SEA', 'United States', 'WA'), ('ORD', 'United States', 'IL'),
                            ('MEM', 'United States', 'TN')])
        self.assertEqual([row['code'] for row in rows], ['SEA', 'ORD', 'MEM'])
        self.assertEqual([row['flag'] for row in rows], ['images/flags/us.svg'] * 3)

    def test_unresolved_stop_does_not_hide_later_known_flags(self):
        rows = self.render([('IAH', 'United States', 'TX'), ('XXXX', None, ''),
                            ('MEM', 'United States', 'TN')])
        self.assertEqual([row['flag'] for row in rows], ['images/flags/us.svg', '', 'images/flags/us.svg'])

    def test_mainland_to_territory_keeps_both_flags(self):
        rows = self.render([('IAH', 'United States', 'TX'), ('TJSJ', 'United States', 'PR')])
        self.assertEqual([row['flag'] for row in rows], ['images/flags/us.svg', 'images/flags/pr.svg'])

    def test_unknown_and_unconfirmed_airports_do_not_get_guessed_flags(self):
        rows = self.render([('KXXX', None, ''), ('YYZ', 'Unknown', '')])
        self.assertEqual([row['flag'] for row in rows], ['', ''])

    def test_code_is_not_used_to_override_recorded_location(self):
        row = self.render([('KABC', 'Canada', 'ON')])[0]
        self.assertEqual(row['flag'], 'images/flags/ca.svg')

    def test_country_aliases_and_accents_use_bundled_assets(self):
        rows = self.render([('AAA', 'US', ''), ('BBB', 'Cote d’Ivoire', ''), ('CCC', 'Turkey', '')])
        self.assertEqual([row['flag'] for row in rows],
                         ['images/flags/us.svg', 'images/flags/ci.svg', 'images/flags/tr.svg'])
        root = Path(__file__).resolve().parents[2] / 'static'
        for row in rows:
            self.assertTrue((root / row['flag']).is_file())
