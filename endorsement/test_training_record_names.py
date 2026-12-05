from django.test import SimpleTestCase
from .models import Endorsement
from .record_names import training_record_title, record_title


class TrainingRecordNameTests(SimpleTestCase):
    def test_title_uses_flight_sequence_not_lesson_sequence(self):
        item = Endorsement(kind='LES', flight_number=5, lesson_number=99)
        self.assertEqual(item.display_title, 'Training Record — Flight 5')
        self.assertEqual(training_record_title(None), 'Training Record')

    def test_filename_and_email_title_include_flight_reference_without_changing_document(self):
        document = {'kind': 'LES', 'pilot_name': 'Sample Pilot'}
        self.assertEqual(record_title(document, 'Signed', flight_number=5),
                         'Training Record — Flight 5 - Sample Pilot - Signed')
        self.assertEqual(document, {'kind': 'LES', 'pilot_name': 'Sample Pilot'})

    def test_formal_endorsement_label_is_unchanged(self):
        item = Endorsement(kind='BFR')
        self.assertEqual(item.display_title, item.get_kind_display())
