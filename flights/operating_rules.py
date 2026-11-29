"""Operating-rule labels shared by forms, APIs, imports and summaries."""
OPERATING_RULE_CHOICES = (
    ('is_91', 'Part 91'),
    ('is_121', 'Part 121'),
    ('is_125', 'Part 125'),
    ('is_135', 'Part 135'),
    ('is_137', 'Part 137'),
)
OPERATING_RULE_FIELDS = tuple(field for field, label in OPERATING_RULE_CHOICES)
OPERATING_RULE_CODES = tuple(field.removeprefix('is_') for field in OPERATING_RULE_FIELDS)
FLIGHT_RULE_CHOICES = tuple((code, f'Part {code}') for code in OPERATING_RULE_CODES)


def default_operating_rule(user):
    from profile.models import Profile
    return Profile.objects.filter(user=user).values_list('default_operating_rule', flat=True).first() or ''


def prepare_flight_rule(data, instance=None, user=None):
    """Apply an account default only to a new flight, never to a saved record."""
    if data.get('simulator', getattr(instance, 'simulator', False)):
        data['operating_rule'] = ''
    elif 'operating_rule' not in data and (instance is None or instance._state.adding):
        owner = user or getattr(instance, 'user', None)
        if owner is not None:
            data['operating_rule'] = default_operating_rule(owner)
    return data
