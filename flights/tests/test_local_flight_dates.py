from datetime import date, datetime, timezone as utc
from io import StringIO
import csv
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, RequestFactory
from django.utils import timezone
from flights.local_dates import (flight_date_timezone, validate_flight_date, current_zone,
    FlightDateTimezoneMiddleware, FUTURE_DATE_MESSAGE)
from flights.record_validation import validate_flight


class LocalFlightDateTests(SimpleTestCase):
    def test_local_midnight_boundary_east_and_west_of_utc(self):
        with patch('django.utils.timezone.now', return_value=datetime(2026,12,2,0,30,tzinfo=utc.utc)):
            with flight_date_timezone('America/Chicago'):
                validate_flight_date(date(2026,12,1))
                with self.assertRaisesMessage(ValidationError, FUTURE_DATE_MESSAGE):
                    validate_flight_date(date(2026,12,2))
            with flight_date_timezone('Pacific/Kiritimati'):
                validate_flight_date(date(2026,12,2))
                with self.assertRaises(ValidationError): validate_flight_date('2026-12-03')

    def test_request_zone_is_validated_and_reset_without_changing_global_timezone(self):
        seen=[]
        middleware=FlightDateTimezoneMiddleware(lambda request: seen.append((current_zone(), timezone.get_current_timezone_name())))
        factory=RequestFactory()
        with timezone.override('UTC'):
            middleware(factory.post('/', HTTP_X_USER_TIMEZONE='Pacific/Kiritimati'))
            request=factory.post('/');request.COOKIES['d2l_timezone']='America%2FChicago';middleware(request)
            middleware(factory.post('/',HTTP_X_USER_TIMEZONE='not/a-zone'))
        self.assertEqual(seen,[('Pacific/Kiritimati','UTC'),('America/Chicago','UTC'),('UTC','UTC')])
        self.assertEqual(current_zone(),'UTC')

    def test_shared_web_and_api_validation_marks_date_for_aircraft_and_devices(self):
        with flight_date_timezone('America/Chicago'), patch('django.utils.timezone.now', return_value=datetime(2026,12,2,0,30,tzinfo=utc.utc)):
            for simulator in (False,True):
                errors=validate_flight({'date':date(2026,12,2),'simulator':simulator},None)
                self.assertEqual(errors['date'], FUTURE_DATE_MESSAGE)

    def test_csv_parser_uses_the_same_local_date(self):
        from csv_app.validation import HEADERS, parse_csv, CSVValidationError
        from csv_app.tests.test_atomic_import import row
        content=StringIO();writer=csv.writer(content);writer.writerow(HEADERS)
        values=row();values[0]='2026-12-02';writer.writerow(values)
        with patch('django.utils.timezone.now', return_value=datetime(2026,12,2,0,30,tzinfo=utc.utc)):
            with flight_date_timezone('America/Chicago'):
                with self.assertRaisesMessage(CSVValidationError, FUTURE_DATE_MESSAGE): parse_csv(content.getvalue())
            with flight_date_timezone('Pacific/Kiritimati'):
                records,_=parse_csv(content.getvalue())
                self.assertEqual(records[0]['date'],date(2026,12,2))
