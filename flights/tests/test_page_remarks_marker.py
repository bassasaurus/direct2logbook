from django.template.loader import render_to_string
from django.test import SimpleTestCase


class PageRemarksMarkerTests(SimpleTestCase):
    def test_marker_is_accessible_and_only_present_for_pages_with_remarks(self):
        marked = render_to_string('flights/page_remarks_marker.html', {'item': {'has_remarks': True}})
        self.assertIn('>R</span>', marked)
        self.assertIn('Contains Remarks', marked)
        self.assertIn('title="Remarks"', marked)
        self.assertEqual(render_to_string('flights/page_remarks_marker.html', {'item': {'has_remarks': False}}).strip(), '')

    def test_route_has_no_letter_markers_but_keeps_expandable_remarks(self):
        flight = {'pk': 1, 'logbook_number': 1, 'route': 'IAH-MEM', 'remarks': 'Training notes',
                  'has_signed_lesson': True, 'approach_set': {'all': []}, 'holding_set': {'all': []}}
        html = render_to_string('flights/logbook.html', {'object_list': [flight]})
        self.assertNotIn('logbook-route-remarks', html)
        self.assertNotIn('logbook-route-lesson', html)
        self.assertIn('data-flight-remarks', html)
        self.assertIn('Training notes', html)

    def test_page_lesson_marker_is_independent_of_remarks(self):
        marked = render_to_string('flights/page_remarks_marker.html', {'item': {'has_lessons': True}})
        self.assertIn('>L</span>', marked)
        self.assertIn('title="Signed Lessons"', marked)
        self.assertNotIn('>R</span>', marked)

    def test_expanded_lesson_includes_the_stored_signature_image(self):
        image = 'data:image/png;base64,c2lnbmF0dXJl'
        flight = {'pk': 1, 'logbook_number': 1, 'route': 'IAH-MEM',
                  'approach_set': {'all': []}, 'holding_set': {'all': []},
                  'logbook_lesson': {'pk': 2, 'body': 'Lesson text', 'signature_image': image}}
        html = render_to_string('flights/logbook.html', {'object_list': [flight]})
        self.assertIn('src="' + image + '" alt="Instructor signature"', html)
        self.assertIn('profile-signature-image', html)

    def test_each_flight_cell_reserves_primary_and_secondary_lines(self):
        flight = {'pk': 1, 'logbook_number': 1, 'route': 'IAH-MEM',
                  'approach_set': {'all': []}, 'holding_set': {'all': []}}
        html = render_to_string('flights/logbook.html', {'object_list': [flight]})
        self.assertEqual(html.count('class="logbook-cell-primary"'), 17)
        self.assertEqual(html.count('class="logbook-cell-secondary'), 17)

    def test_four_approaches_use_two_columns_without_losing_counts(self):
        flight = {'pk': 1, 'logbook_number': 1, 'route': 'IAH-MEM', 'holding_set': {'all': []},
                  'approach_set': {'all': [{'approach_type': kind, 'number': 1, 'airport': 'HOU'} for kind in ['ILS', 'RNAV', 'VOR', 'LOC']]}}
        html = render_to_string('flights/logbook.html', {'object_list': [flight]})
        self.assertIn('class="logbook-approach-grid"', html)
        self.assertIn('class="logbook-cell-secondary" hidden', html)
        for kind in ['ILS', 'RNAV', 'VOR', 'LOC']:
            self.assertIn('HOU ' + kind + '-1', html)
        self.assertNotIn('Total 4', html)
        flight['approach_set']['all'] = flight['approach_set']['all'][:2]
        self.assertNotIn('logbook-approach-grid', render_to_string('flights/logbook.html', {'object_list': [flight]}))
