import warnings
from decimal import Decimal

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from api.serializers import FlightSerializer


class FlightDurationValidationTests(SimpleTestCase):
    def test_serializer_fields_construct_without_numeric_bound_warnings(self):
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "error",
                message=r"(?:min|max)_value should be an integer or Decimal instance\.",
                category=UserWarning,
            )
            fields = FlightSerializer().fields

        self.assertIn("duration", fields)

    def test_duration_requires_positive_values_up_to_sixty(self):
        field = FlightSerializer().fields["duration"]

        self.assertEqual(field.run_validation("0.1"), Decimal("0.1"))
        self.assertEqual(field.run_validation("60.0"), Decimal("60.0"))
        for value in ("0.0", "-0.1", None, "", "60.1"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                field.run_validation(value)
