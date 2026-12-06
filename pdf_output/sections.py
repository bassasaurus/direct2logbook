"""Stable identifiers for the portions of a logbook PDF export."""
SECTION_CHOICES = (
    ('cover', 'Cover Page'),
    ('totals', 'Totals'),
    ('flights', 'Flight Logbook'),
    ('remarks', 'Remarks'),
    ('lessons', 'Signed Lesson Details'),
    ('simulators', 'Simulator Sessions'),
    ('ground', 'Ground Training'),
    ('endorsements', 'Endorsements'),
)
DEFAULT_SECTIONS = tuple(key for key, _ in SECTION_CHOICES)


def validate_sections(sections):
    if not isinstance(sections, (list, tuple)) or not sections:
        raise ValueError('Choose at least one portion to include.')
    # Preserve any queued request from before Cover and Totals were separated.
    sections = [part for key in sections for part in (('cover', 'totals') if key == 'summary' else (key,))]
    if any(not isinstance(key, str) or key not in DEFAULT_SECTIONS for key in sections):
        raise ValueError('Choose valid PDF portions.')
    chosen = set(sections)
    if 'lessons' in chosen and not chosen.intersection(('flights', 'simulators')):
        raise ValueError('Include Flight Logbook or Simulator Sessions with Signed Lesson Details.')
    if 'remarks' in chosen and not chosen.intersection(('flights', 'simulators')):
        raise ValueError('Include Flight Logbook or Simulator Sessions with Remarks.')
    return [key for key in DEFAULT_SECTIONS if key in chosen]
