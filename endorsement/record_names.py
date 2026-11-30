"""Consistent, filesystem- and email-header-safe signed record identifiers."""
import re
from .catalog import display_label


def record_title(document, status):
    def component(value, byte_limit):
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '-', value).strip(' .')
        return value.encode('utf-8')[:byte_limit].decode('utf-8', errors='ignore').strip(' .')
    name = component(document.get('pilot_name') or 'Pilot', 80) or 'Pilot'
    title = component(display_label(document['kind']), 200-len(name.encode('utf-8'))-len(status)-6) or 'Endorsement'
    return f'{title} - {name} - {status}'
