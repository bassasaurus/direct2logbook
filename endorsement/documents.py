"""Endorsement wording, canonical hashes, and immutable document preparation."""
from datetime import timedelta
import hashlib
import json
from logbook.date_formats import display_date
from .catalog import CATALOG, VERSION, render_body, short_label

TEMPLATE_VERSION = 'FAA-61-65K-2025-11-14-v1'
RESPONSIBILITY = 'The pilot and instructor are responsible for reviewing, retaining, and presenting their endorsement records. Download and keep a copy of each signed endorsement.'
CONSENT_VERSION = 'instructor-signing-v1'
CONSENT = 'I am the instructor named above. I have reviewed this endorsement and sign it to certify the stated completion. Send a copy to the pilot and me.'


def consent_for(form):
    if (form.data.get('kind') or form.initial.get('kind')) in ('LES', 'GND'):
        return 'I am the instructor named above. I have reviewed these lesson details and sign this training record.'
    if (form.data.get('kind') or form.initial.get('kind')) in ('BFR','IPC'):
        return CONSENT
    return 'I am the person named above. I am authorized to make this certification, have reviewed all details and limitations, and intend to sign it. Send a copy to the pilot and me.'


def digest(value):
    from django.core.serializers.json import DjangoJSONEncoder
    return hashlib.sha256(json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def endorsement_text(document, *, partial=False):
    if document['kind'] not in ('BFR', 'IPC'):
        return render_body(document, partial=partial)
    grade = f"{document['pilot_grade']}, " if document.get('pilot_grade') else ""
    base = f"I certify that {document['pilot_name']}, {grade}{document['pilot_certificate']}, has satisfactorily completed "
    completed = document['completed_date'] if partial and str(document['completed_date']).startswith('[') else display_date(document['completed_date'])
    if document['kind'] == 'BFR':
        return base + f'a flight review of 14 CFR § 61.56(a) on {completed}.'
    platform = {'aircraft':'aircraft', 'FFS':'full flight simulator', 'FTD':'flight training device'}.get(document['platform'], document['platform'])
    return base + f"the instrument proficiency check of 14 CFR § 61.57(d) in a {document['aircraft_model']} {platform} on {completed}."


def build_document(data, *, detail_names, catalog_entry):
    keys = ('kind', 'pilot_name', 'pilot_grade', 'pilot_certificate', 'pilot_email', 'aircraft_model',
            'instructor_name', 'instructor_certificate', 'instructor_email', 'instructor_date_type')
    result = {**{key: data[key] for key in keys}, 'instructor_end_date': data['instructor_end_date'].isoformat() if data.get('instructor_end_date') else '',
            'completed_date': data['completed_date'].isoformat(), 'platform': data['platform'],
            'category': data['category'], 'template_version': TEMPLATE_VERSION}
    if data.get('issuing_instructor'):
        result['issuing_instructor'] = True
    if data['kind'] not in ('BFR', 'IPC'):
        result.update(template_version=VERSION, kind_label=short_label(data['kind']), reference=CATALOG[data['kind']]['reference'],
            details={name: data[name].isoformat() if hasattr(data[name], 'isoformat') else str(data[name]) if name.startswith('detail_') else data[name] for name in detail_names})
        if data.get('authorization_days'):
            anchor_field=catalog_entry.get('authorization_training_date_field') or 'completed_date'
            result['authorization_expires'] = (data[anchor_field] + timedelta(days=data['authorization_days'])).isoformat()
            if catalog_entry.get('authorization_training_date_field'):
                result['authorization_training_date'] = data[anchor_field].isoformat()
            if catalog_entry.get('authorization_uses_endorsement_date'):
                result['authorization_endorsement_date'] = data['completed_date'].isoformat()
    return result


def signing_payload(form, flight):
    return {'flight_reference': str(flight.logbook_number) if flight else None, 'document': form.document(), 'body': form.cleaned_data['expected_body'],
               'strokes': form.cleaned_data['strokes'], 'aspect_ratio': form.cleaned_data['stroke_aspect_ratio'],
               'flight_index': flight.pk if flight else None, 'signed_at': form.cleaned_data['signed_at'].isoformat()}
