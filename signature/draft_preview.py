"""Unsigned presentation only; placeholders never enter a signable document."""
from string import Formatter
from django.core.exceptions import ValidationError
from logbook.date_formats import display_date
from .catalog import CATALOG, signer_date_applies, field_specs
from .endorsements import endorsement_text


def draft_preview(form):
    kind = form.data.get('kind') or form.initial.get('kind')
    if kind not in CATALOG:
        return {'body':'', 'credentials':''}
    row = CATALOG[kind]
    tokens = {name for _,name,_,_ in Formatter().parse(row['body']) if name}
    values = {}
    specs = {spec['name']:spec for spec in field_specs(kind)}
    for name, field in form.fields.items():
        if form.is_bound:
            value = getattr(form, 'cleaned_data', {}).get(name)
        else:
            try:
                value = field.clean(form[name].value())
            except ValidationError:
                value = None
        if value is None or value == '':
            spec = specs.get(name,{})
            rule = spec.get('visible_when')
            conditional_required = rule and spec.get('required_when_visible') and getattr(form,'cleaned_data',{}).get(rule['field']) in rule['values']
            value = '[' + (field.label or name.replace('_',' ').title()).replace(' (Optional)', '') + ']' if name in tokens or field.required or conditional_required or name in ('completed_date','platform','weather_limitations','instructor_name','instructor_certificate','instructor_end_date') else ''
        values[name] = value.isoformat() if hasattr(value,'isoformat') else value
    values['kind'] = kind
    values['details'] = {name:values[name] for name in form.detail_names}
    body = endorsement_text(values, partial=True)
    credentials = f"/s/ [Instructor Signature] · {values['instructor_name']} · {values['instructor_certificate']}"
    if signer_date_applies(values):
        end = values['instructor_end_date']
        if end and not str(end).startswith('['):
            end = display_date(end)
        credentials += f" · {values['instructor_date_type'] or '[Instructor Date]'} {end}"
    return {'body':body, 'credentials':credentials}
