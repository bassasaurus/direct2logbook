"""The same server-side field schema and validation for web and mobile."""
from .catalog import CATALOG, field_specs, ISSUERS, GROUPS, short_label, faa_designator, navigation_label, navigation_group, presentation
from .endorsements import EndorsementForm
from django.utils import timezone


def catalog_response(user, flight=None, include_kind=None):
    origin = 'flight' if flight else 'training'
    form = EndorsementForm(flight=flight, user=user, details_only=True, origin=origin)
    rows = []
    choices = list(form.fields['kind'].choices)
    if include_kind in CATALOG and include_kind not in dict(choices):
        choices.append((include_kind, short_label(include_kind)))
    for kind, label in choices:
        entry = CATALOG[kind]
        rows.append({**entry, **presentation(kind), 'group':navigation_group(kind), 'label':short_label(kind), 'navigation_label':navigation_label(kind), 'faa_designator':faa_designator(kind), 'fields':field_specs(kind), 'issuer_label':ISSUERS[entry['issuer']],
                     'needs_pilot_certificate':kind in ('BFR','IPC') or '{pilot_certificate}' in entry['body'],
                     'needs_aircraft':kind=='IPC' or '{aircraft_model}' in entry['body'],
                     'needs_instructor_date':entry['issuer']=='flight_instructor',
                     'endorsement_date_default':timezone.now().date().isoformat() if presentation(kind)['date_label']=='Endorsement Date' else None})
    return {'catalog':rows, 'groups':GROUPS, 'initial':{key:str(value) if hasattr(value,'isoformat') else value for key,value in form.initial.items()},
            'origin':origin, 'instructor_features_enabled':bool(user.profile.cfi_features_enabled)}


def preview_response(user, data, flight=None):
    # Corrections are checked for ownership, type, and instructor by the form.
    origin = None if data.get('supersedes') else 'ground' if data.get('kind') == 'GND' else 'flight' if flight else 'training'
    form = EndorsementForm(data, flight=flight, user=user, details_only=True, origin=origin)
    valid = form.is_valid()
    from .draft_preview import draft_preview
    draft = draft_preview(form)
    from .templatetags.endorsement_display import training_body
    return {'valid':valid, 'errors':form.errors.get_json_data(),
            'body':form.cleaned_data['expected_body'] if valid else '',
            'preview_body':training_body(form.cleaned_data['expected_body'] if valid else draft['body'], form.data.get('kind') or form.initial.get('kind')),
            'preview_credentials':draft['credentials'],
            'authorization_preview':form.authorization_preview(),
            'document':form.document() if valid else None}, form
