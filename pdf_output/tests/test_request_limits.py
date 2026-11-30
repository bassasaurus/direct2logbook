import uuid
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone
from pdf_output.models import PDFRequest
from pdf_output.views import PDFView


@override_settings(SECURE_SSL_REDIRECT=False)
class PDFRequestLimitTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='pdf_limit')
        self.client.force_login(self.user)
        self.url = reverse('pdf', args=[self.user.pk])

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_repeated_pending_requests_share_job(self, queue):
        first = self.client.post(self.url)
        second = self.client.post(self.url)
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.json()['status_url'], first.json()['status_url'])
        self.assertEqual(PDFRequest.objects.count(), 1)
        queue.assert_called_once()

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_recent_terminal_requests_have_cooldown(self, queue):
        for state in [PDFRequest.Status.SENT, PDFRequest.Status.FAILED]:
            PDFRequest.objects.all().delete()
            PDFRequest.objects.create(user=self.user, task_id=str(uuid.uuid4()), status=state)
            response = self.client.post(self.url)
            self.assertEqual(response.status_code, 429)
            self.assertGreater(int(response['Retry-After']), 0)
        queue.assert_not_called()
        PDFRequest.objects.update(created_at=timezone.now() - timedelta(minutes=6))
        self.assertEqual(self.client.post(self.url).status_code, 202)
        queue.assert_called_once()

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_old_pending_or_uncertain_delivery_does_not_queue_again(self, queue):
        job = PDFRequest.objects.create(user=self.user, task_id=str(uuid.uuid4()))
        PDFRequest.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.post(self.url).status_code, 202)
        PDFRequest.objects.filter(pk=job.pk).update(status=PDFRequest.Status.UNCERTAIN)
        self.assertEqual(self.client.post(self.url).status_code, 409)
        queue.assert_not_called()


@override_settings(SECURE_SSL_REDIRECT=False)
class ConcurrentPDFRequestTests(TransactionTestCase):
    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_simultaneous_requests_only_enqueue_once(self, queue):
        user = get_user_model().objects.create_user(username='pdf_parallel')
        def submit(_):
            close_old_connections()
            try:
                request = RequestFactory().post('/pdf/')
                request.user = get_user_model().objects.get(pk=user.pk)
                request.session = {}
                request._dont_enforce_csrf_checks = True
                return PDFView(request, user.pk).status_code
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(submit, range(4))), [202] * 4)
        self.assertEqual(PDFRequest.objects.count(), 1)
        queue.assert_called_once()
