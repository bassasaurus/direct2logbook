"""Preview provenance and stable execution contracts after orchestration extraction."""
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase
from flights.tests.factories import with_part_91_default
from csv_app import csv_import as public
from csv_app.models import CSVImportBatch
from csv_app.orchestration import execution
from csv_app.orchestration.preview_state import prepare_preview
from csv_app.tests.test_atomic_import import content, row


class ExecutionContracts(SimpleTestCase):
    def test_old_imports_and_queued_task_name_remain_stable(self):
        self.assertIs(public.csv_import, execution.csv_import)
        self.assertIs(public.confirm_csv_import, execution.confirm_csv_import)
        self.assertEqual(execution.csv_import.name, 'csv_app.csv_import.csv_import')


class PreviewStateTests(TestCase):
    def test_staging_preserves_exclusions_source_lines_and_review_metadata(self):
        user=with_part_91_default(get_user_model().objects.create_user('preview-orchestration'))
        batch=CSVImportBatch(user=user, column_mapping={
            'aircraft':{'excluded_registrations':['N12345']}, '_xc_mode':{'value':'review'}},
            source_metadata={'excluded_source_lines':[3], 'record_choices':{'test':'choice'},
                'role_times':True, 'source_errors':{'4':'source warning'}})
        raw=content([row(**{'7':''}),row(**{'2':'N45678','7':''}),row(**{'2':'N98765','7':''})])
        normalized=prepare_preview(batch,user,raw)
        self.assertEqual(batch.content,normalized)
        self.assertTrue(batch.mapping_complete)
        self.assertTrue(batch._state.adding)  # UUIDs exist before the preview is saved.
        self.assertFalse(CSVImportBatch.objects.filter(pk=batch.pk).exists())
        self.assertEqual(batch.row_count,3)
        rows=batch.row_data['rows']
        self.assertEqual([r['line'] for r in rows],[2,3,4])
        self.assertEqual([r['excluded'] for r in rows],[True,True,False])
        self.assertTrue(all(r['needs_xc_review'] for r in rows))
        self.assertEqual(batch.row_data['record_choices'],{'test':'choice'})
        self.assertTrue(batch.row_data['role_times'])
        self.assertEqual(batch.row_data['source_errors'],{'4':'source warning'})
        self.assertIn('operating rules',normalized)
        from flights.models import Flight
        self.assertEqual(Flight.objects.filter(user=user).count(),0)
