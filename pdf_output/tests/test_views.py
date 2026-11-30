from unittest.mock import patch
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from profile.tests.signature_fixtures import save_signature
from pdf_output.models import PDFRequest


@override_settings(SECURE_SSL_REDIRECT=False, SIGNATURE_ENCRYPTION_KEYS=["c2lnbmF0dXJlLXRlc3Qta2V5LW9ubHktMzItYnl0ZXM="])
class PDFOutputViewsTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="pdf_testuser", password="testpass", email="pdf@example.com"
        )
        self.client.force_login(self.user)
        self.signature = save_signature(
            user=self.user,
            image=(
                "data:image/png;base64,"
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
                "AAAAC0lEQVR42mP8/x8AAwMCAO+aP1sAAAAASUVORK5CYII="
            ),
        )

    def test_signature_create_view_get(self):
        response = self.client.get(reverse("signature_create"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "profile/signature_form.html")
        self.assertIn("signature", response.context["form"].fields)

    def test_signature_delete_view_get(self):
        response = self.client.get(
            reverse("signature_delete", args=[self.signature.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "profile/signature_confirm_delete.html")
        self.assertContains(response, "Delete")

    @patch("pdf_output.views.pdf_generate.apply_async")
    def test_pdf_view_post(self, mock_pdf_generate):
        mock_pdf_generate.return_value = SimpleNamespace(id='pdf-task-test')
        response = self.client.post(reverse("pdf", args=[self.user.pk]))

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['status'], 'queued')
        self.assertEqual(response.json()['task_id'], PDFRequest.objects.get().task_id)
        mock_pdf_generate.assert_called_once_with(
            args=(self.user.pk,), kwargs={'request_id': str(PDFRequest.objects.get().pk)},
            task_id=PDFRequest.objects.get().task_id, retry=False,
        )
