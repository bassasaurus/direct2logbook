"""Explicit preferences for historical GA test fixtures."""

def with_part_91_default(user):
    profile = user.profile
    profile.default_operating_rule = '91'
    profile.save(update_fields=['default_operating_rule'])
    return user
