"""HTTP/security contracts across the CSV wizard's view-module boundaries."""
from datetime import timedelta
from unittest.mock import patch
import uuid

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from csv_app import views
from csv_app.models import CSVImportBatch
from flights.tests.factories import with_part_91_default


HANDLERS = (
    ('csv_inspect', 'csv_inspect_view', {}),
    ('csv_workbook', 'csv_workbook_view', {'batch_id': None}),
    ('csv_mapping', 'csv_mapping_view', {'batch_id': None}),
    ('csv_aircraft_lookup', 'csv_aircraft_lookup_view', {'batch_id': None}),
    ('csv_records', 'csv_records_view', {'batch_id': None}),
    ('csv_create_record', 'csv_create_record_view', {'batch_id': None, 'kind': 'aircraft', 'index': 0}),
    ('csv_rows', 'csv_rows_view', {'batch_id': None}),
    ('csv_date_order', 'csv_date_order_view', {'batch_id': None}),
    ('csv_overlaps', 'csv_overlaps_view', {'batch_id': None}),
    ('csv_preview', 'csv_preview_view', {'batch_id': None}),
    ('csv_upload', 'csv_upload_view', {}),
    ('csv_import_status', 'csv_import_status', {'batch_id': None}),
    ('csv_download', 'csv_download_view', {}),
    ('csv_template', 'csv_template_view', {}),
)
RENDERED = {'csv_mapping', 'csv_aircraft_lookup', 'csv_date_order', 'csv_preview'}
PLAIN = {'csv_records', 'csv_create_record', 'csv_rows', 'csv_overlaps'}


@override_settings(SECURE_SSL_REDIRECT=False)
class CSVViewBoundaryTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('csv-view-boundaries'))
        self.other = with_part_91_default(get_user_model().objects.create_user('csv-view-other'))
        self.client.force_login(self.user)

    def url(self, name, kwargs, batch_id):
        return reverse(name, kwargs={key: batch_id if value is None else value for key, value in kwargs.items()})

    def batch(self, **values):
        return CSVImportBatch.objects.create(user=self.user, content='', row_count=0, **values)

    def test_public_handlers_keep_url_resolution_and_login_protection(self):
        batch_id = uuid.uuid4()
        anonymous = Client()
        for name, function, kwargs in HANDLERS:
            with self.subTest(name=name):
                url = self.url(name, kwargs, batch_id)
                self.assertIs(resolve(url).func, getattr(views, function))
                self.assertEqual(anonymous.get(url).status_code, 302)

    def test_postable_stages_keep_csrf_protection(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.user)
        read_only = {'csv_preview', 'csv_import_status', 'csv_download', 'csv_template'}
        for name, _, kwargs in HANDLERS:
            if name not in read_only:
                with self.subTest(name=name):
                    self.assertEqual(browser.post(self.url(name, kwargs, uuid.uuid4())).status_code, 403)

    def test_batch_routes_do_not_disclose_another_accounts_preview(self):
        batch = self.batch()
        self.client.force_login(self.other)
        for name, _, kwargs in HANDLERS:
            if 'batch_id' in kwargs:
                with self.subTest(name=name):
                    method = self.client.post if name == 'csv_workbook' else self.client.get
                    self.assertEqual(method(self.url(name, kwargs, batch.pk)).status_code, 404)

    def test_expired_and_submitted_editing_responses_keep_their_status_and_format(self):
        expired = self.batch()
        CSVImportBatch.objects.filter(pk=expired.pk).update(created_at=timezone.now() - timedelta(days=1))
        submitted = self.batch(status=CSVImportBatch.Status.QUEUED)
        completed = self.batch(status=CSVImportBatch.Status.COMPLETED, completed=True)
        for batch, status in ((expired, 410), (submitted, 409), (completed, 409)):
            for name, _, kwargs in HANDLERS:
                if name not in RENDERED | PLAIN:
                    continue
                with self.subTest(name=name, status=status, batch=batch.pk):
                    response = self.client.get(self.url(name, kwargs, batch.pk))
                    self.assertEqual(response.status_code, status)
                    if name in RENDERED:
                        self.assertTemplateUsed(response, 'csv_app/inspect_csv.html')
                        self.assertIn('wizard_error', response.context)
                    else:
                        self.assertEqual(response.content.decode(),
                            'This CSV preview has expired. Upload and inspect the file again.' if status == 410
                            else 'This import has already been submitted.')

    def test_status_and_duplicate_submission_remain_available_after_completion(self):
        batch = self.batch(status=CSVImportBatch.Status.COMPLETED, completed=True)
        response = self.client.get(reverse('csv_import_status', args=[batch.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response.json()['status'], 'completed')
        with patch('csv_app.views.review.queue_csv_import', return_value=(batch, True)):
            response = self.client.post(reverse('csv_upload'), {'batch_id': str(batch.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['already_completed'])
