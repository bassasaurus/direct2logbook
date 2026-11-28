from datetime import date
from django.test import SimpleTestCase, TestCase, override_settings
from django.core.exceptions import ValidationError
from django.urls import reverse
from cryptography.fernet import Fernet
from .month_fields import MonthEndDateField, MonthInput
from .endorsements import EndorsementForm
from . import test_endorsements as fixtures


class MonthFieldTests(SimpleTestCase):
    def test_month_is_normalized_to_its_last_day_including_leap_years(self):
        field=MonthEndDateField()
        for value,expected in [('2028-02',date(2028,2,29)),('2027-02',date(2027,2,28)),('2026-04',date(2026,4,30)),('2026-12',date(2026,12,31))]:
            with self.subTest(value=value):self.assertEqual(field.clean(value),expected)
        for value in ['2026-00','2026-13','0000-01','2026-2','not-a-month']:
            with self.subTest(value=value),self.assertRaises(ValidationError):field.clean(value)

    def test_existing_full_dates_remain_unchanged_for_signed_request_compatibility(self):
        self.assertEqual(MonthEndDateField().clean('2026-11-15'),date(2026,11,15))
        self.assertEqual(MonthInput().format_value(date(2026,11,15)),'2026-11')
        self.assertEqual(MonthInput().format_value('2026-11-15'),'2026-11')


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],SIGNATURE_ENCRYPTION_KEY_FILE='')
class InstructorMonthCaptureTests(TestCase):
    setUp=fixtures.EndorsementTests.setUp
    payload=fixtures.EndorsementTests.payload
    sign_form=fixtures.EndorsementTests.sign_form

    def test_signed_snapshot_has_month_end_but_completion_keeps_its_actual_day(self):
        data=self.payload();data['instructor_end_date']='2028-02'
        form=EndorsementForm(data,flight=self.flight,user=self.user)
        self.assertTrue(form.is_valid(),form.errors)
        item,_=self.sign_form(form,data)
        self.assertEqual(item.signed_data['document']['instructor_end_date'],'2028-02-29')
        self.assertEqual(item.signed_data['document']['completed_date'],self.flight.date.isoformat())
        self.assertEqual(item.completed_date,self.flight.date)

    def test_only_instructor_end_date_uses_month_picker(self):
        self.client.force_login(self.user)
        response=self.client.get(reverse('endorsement_create',args=[self.flight.pk]))
        self.assertContains(response,'type="month" name="instructor_end_date"')
        self.assertNotContains(response,'$("#id_instructor_end_date").datepicker')
        self.assertContains(response,'js/endorsement_calendar.js')
        self.assertNotContains(response,'$("#id_completed_date").datepicker')
