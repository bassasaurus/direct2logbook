"""Legacy model validators and upload callback shared through flights.models."""
from django.core.validators import MinValueValidator, RegexValidator


BOOL_CHOICES = ((True, 'Yes'), (False, 'No', None, ''))

positive_validator = MinValueValidator(0, "Must be a positive number > 0.1")

route_match = r'((?:[A-Z]{3,4}\-?)+)'
route_validator = RegexValidator(
    route_match, "Must be UPPERCASE in a combination of ATA-ICAO")


def user_directory_path(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    return 'user_{0}/{1}'.format(instance.user.id, filename)

# Historical migrations serialize this callback through the original public path.
user_directory_path.__module__ = 'flights.models'
