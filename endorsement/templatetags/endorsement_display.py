from django import template

register = template.Library()


@register.filter
def training_body(value, kind):
    """Add a presentation-only line break without changing the signed payload."""
    text = str(value or '')
    if kind == 'LES':
        return text.replace(' Lesson details:', '\nLesson details:', 1)
    return text
