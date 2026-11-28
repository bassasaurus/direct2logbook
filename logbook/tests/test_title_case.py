from django.test import SimpleTestCase
from logbook.title_case import title_case

class TitleCaseTests(SimpleTestCase):
    def test_titles_use_book_capitalization_and_preserve_aircraft_acronyms_and_values(self):
        cases={
            'completion of a flight review':'Completion of a Flight Review',
            'review of deficiencies identified on airman knowledge test':'Review of Deficiencies Identified on Airman Knowledge Test',
            'to and from':'To and From',
            'FAA IPC in a B737 with RNAV and WINGS':'FAA IPC in a B737 with RNAV and WINGS',
            'iOS TestFlight and Direct2Logbook':'iOS TestFlight and Direct2Logbook',
            'IAH':'IAH',
            'MEM':'MEM',
            'KIAH':'KIAH',
            'IAH / ICAO KIAH / IATA IAH':'IAH / ICAO KIAH / IATA IAH',
            'SEA-ORD-MEM':'SEA-ORD-MEM',
            'https://example.com/caseSensitive':'https://example.com/caseSensitive',
            '##.#':'##.#',
        }
        for value,expected in cases.items():
            with self.subTest(value=value):self.assertEqual(title_case(value),expected)
