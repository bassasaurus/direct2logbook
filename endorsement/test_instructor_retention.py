"""Instructor list retention never deletes or changes signed documents."""
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Endorsement, InstructorTestResult, InstructorTestResultEvent
from .instructor_records import retained_instructor_records, retention_until, test_result_summary
from . import test_instructor_records as fixtures


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class InstructorListRetentionTests(TestCase):
    setUp = fixtures.InstructorRecordsTests.setUp
    payload = fixtures.InstructorRecordsTests.payload
    sign_form = fixtures.InstructorRecordsTests.sign_form
    cfi_form = fixtures.InstructorRecordsTests.cfi_form

    def issue_on(self, day, kind='BFR'):
        moment = datetime.combine(day, datetime.min.time(), tzinfo=datetime_timezone.utc) + timedelta(hours=12)
        with patch('django.utils.timezone.now', return_value=moment):
            return self.sign_form(*self.cfi_form(kind, completed_date=day.isoformat()))[0]

    def test_entire_three_year_anniversary_is_retained_then_only_list_membership_changes(self):
        item = self.issue_on(date(2023, 12, 3))
        original = (item.encrypted_data, item.fingerprint, item.request_fingerprint, item.signed_data)
        for day, present in [(date(2026, 12, 2), True), (date(2026, 12, 3), True), (date(2026, 12, 4), False)]:
            with self.subTest(day=day):
                self.assertEqual(retained_instructor_records(today=day).filter(pk=item.pk).exists(), present)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data, item.fingerprint, item.request_fingerprint, item.signed_data), original)
        self.assertEqual(item.deliveries.count(), 2)

    def test_web_and_mobile_lists_match_and_old_signed_document_and_pdf_remain_accessible(self):
        old = self.issue_on(date(2023, 12, 2))
        boundary = self.issue_on(date(2023, 12, 3))
        recent = self.issue_on(date(2026, 12, 1))
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 12, 3)):
            web = self.client.get(reverse('training') + '?tab=cfi')
            api = self.api.get('/api/mobile/instructor/')
            self.assertEqual({row['endorsement'].pk for row in web.context['cfi_records']}, {boundary.pk, recent.pk})
            self.assertEqual({row['id'] for row in api.data['endorsements']}, {boundary.pk, recent.pk})
            self.assertEqual(self.client.get(reverse('endorsement_detail', args=[old.pk])).status_code, 200)
            pdf = self.client.get(reverse('endorsement_pdf', args=[old.pk]))
            self.assertEqual(pdf.status_code, 200)
            self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertEqual(Endorsement.objects.filter(pk__in=[old.pk, boundary.pk, recent.pk]).count(), 3)

    def test_received_endorsements_are_not_filtered_out_of_the_pilots_list(self):
        day = date(2023, 12, 1)
        moment = datetime(2023, 12, 1, 12, tzinfo=datetime_timezone.utc)
        with patch('django.utils.timezone.now', return_value=moment):
            item = self.sign_form(*self.cfi_form(completed_date=day.isoformat(),
                issuing_instructor=False, instructor_email='instructor@example.test'))[0]
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 12, 3)):
            web = self.client.get(reverse('training'))
            self.assertIn(item.pk, [row['endorsement'].pk for row in web.context['endorsements']])
            api = self.api.get('/api/mobile/endorsements/')
            self.assertIn(item.pk, [row['id'] for row in api.data['endorsements']])
        self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())

    def test_later_result_update_extends_list_retention_and_keeps_history(self):
        item = self.issue_on(date(2022, 12, 1), 'A36')
        with patch('django.utils.timezone.now', return_value=datetime(2024, 5, 10, 12, tzinfo=datetime_timezone.utc)):
            result = InstructorTestResult.objects.create(endorsement=item, outcome='passed', test_date=date(2024, 5, 9))
            event = InstructorTestResultEvent.objects.create(record=result, outcome='passed', test_date=result.test_date)
        item.refresh_from_db()
        self.assertEqual(retention_until(item), date(2027, 5, 10))
        self.assertTrue(retained_instructor_records(today=date(2027, 5, 10)).filter(pk=item.pk).exists())
        self.assertFalse(retained_instructor_records(today=date(2027, 5, 11)).filter(pk=item.pk).exists())
        self.assertTrue(InstructorTestResultEvent.objects.filter(pk=event.pk).exists())
        self.assertEqual(test_result_summary(self.user)['passed'], 1)

    def test_leap_day_boundaries_agree_with_displayed_retention_date(self):
        for signed_day, last_day in [(date(2024, 2, 29), date(2027, 2, 28)),
                                     (date(2025, 2, 28), date(2028, 2, 28)),
                                     (date(2025, 3, 1), date(2028, 3, 1))]:
            item = self.issue_on(signed_day)
            with self.subTest(signed_day=signed_day):
                self.assertEqual(retention_until(item), last_day)
                self.assertTrue(retained_instructor_records(today=last_day).filter(pk=item.pk).exists())
                self.assertFalse(retained_instructor_records(today=last_day + timedelta(days=1)).filter(pk=item.pk).exists())

    def test_queryset_preserves_owner_filter(self):
        item = self.issue_on(date(2026, 12, 1))
        self.assertTrue(retained_instructor_records(Endorsement.objects.filter(user=self.user)).filter(pk=item.pk).exists())
        self.assertFalse(retained_instructor_records(Endorsement.objects.filter(user=self.other)).exists())
