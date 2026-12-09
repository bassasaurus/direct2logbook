"""Additional flight details included in the Profile CSV download.

Internal indexes, database IDs, legacy metadata, airport choices, map caches,
and diagnostic fields are deliberately excluded.
"""
EXTRA_FLIGHT_FIELDS = (
    'training_program', 'intercepting_tracking',
)
EXPORT_ONLY_HEADERS = [name.replace('_', ' ') for name in EXTRA_FLIGHT_FIELDS]
