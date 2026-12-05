from django.test import TestCase
from django.core.exceptions import ValidationError
from flights.approach_locations import normalize_runway, route_airports
from flights.forms import ApproachForm
from csv_app.approaches import approach_details, format_approaches
from csv_app.validation import CSVValidationError


class ApproachLocationTests(TestCase):
    def test_route_choices_are_unique_with_blank_selection(self):
        self.assertEqual(route_airports('iah mem-iah'), ['IAH', 'MEM'])
        form = ApproachForm(route='IAH-MEM-IAH')
        self.assertEqual(form.fields['airport'].choices, [('', 'Airport'), ('IAH', 'IAH'), ('MEM', 'MEM')])
        self.assertFalse(ApproachForm(data={'approach_type':'ILS', 'number':1, 'airport':'AXH', 'runway':'18R'},route='IAH-MEM').is_valid())

    def test_manual_runway_validation(self):
        for raw, expected in [('9l','09L'), ('36c','36C'), ('18R','18R'), ('','')]:
            self.assertEqual(normalize_runway(raw), expected)
        for raw in ('00', '37', '18X', 'abc', '-1'):
            with self.assertRaises(ValidationError):
                normalize_runway(raw)

    def test_csv_preserves_same_type_at_distinct_airports_and_runways(self):
        rows=[{'approach_type':'ILS','number':1,'runway':'18R','airport':'MEM'},
              {'approach_type':'ILS','number':2,'runway':'09L','airport':'IAH'},
              {'approach_type':'LPV','number':1}]
        self.assertEqual(approach_details(format_approaches(rows),4), rows)
        self.assertEqual(approach_details('ILS: 2'), [{'approach_type':'ILS','number':2}])
        with self.assertRaises(CSVValidationError):
            approach_details('ILS RWY 37 @MEM: 1')
