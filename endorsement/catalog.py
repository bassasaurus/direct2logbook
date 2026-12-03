"""Versioned FAA sample wording and the application's agreed navigation rules.

Source: FAA AC 61-65K (November 14, 2025), Appendix A. These are
certifications made by the signer, not an app determination of eligibility.
Named-test defaults remain editable for the particular rating/category.
"""
from datetime import date, timedelta
import calendar
import json
from pathlib import Path
from string import Formatter
from django import forms
from logbook.title_case import title_case
from logbook.date_formats import display_date
from logbook.date_fields import NamedDateInput

CATALOG = json.loads(Path(__file__).with_name('endorsement_catalog.json').read_text())
KNOWLEDGE_CERTIFICATES = {
    'A17': 'Sport Pilot', 'A29': 'Recreational Pilot', 'A36': 'Private Pilot',
    'A38': 'Commercial Pilot', 'A42': 'Instrument Rating',
    'A46': 'Flight Instructor', 'A52': 'Sport Pilot Flight Instructor',
}

PRACTICAL_TESTS = {
    'A01': ('Practical Test Prerequisites', 'Practical Test - Prerequisites'),
    'A20': ('Sport Pilot', 'Sport Pilot - Practical Test'),
    'A21': ('Sport Pilot - Completion', 'Sport Pilot - Practical Test Completion'),
    'A30': ('Recreational Pilot', 'Recreational Pilot - Practical Test'),
    'A37': ('Private Pilot', 'Private Pilot - Practical Test'),
    'A39': ('Commercial Pilot', 'Commercial Pilot - Practical Test'),
    'A43': ('Instrument Rating', 'Instrument Rating - Practical Test'),
    'A44': ('Instrument Rating - Prerequisites', 'Instrument Rating - Practical Test Prerequisites'),
    'A47': ('Flight Instructor', 'Flight Instructor - Practical Test'),
    'A48': ('Instrument Instructor', 'Instrument Instructor - Practical Test'),
    'A55': ('Sport Pilot Flight Instructor', 'Sport Pilot Flight Instructor - Practical Test'),
    'A56': ('Sport Pilot Flight Instructor - Completion', 'Sport Pilot Flight Instructor - Practical Test Completion'),
    'A78': ('Additional Category or Class', 'Additional Category or Class - Practical Test (Other Than ATP)'),
    'A79': ('Type Rating (Other Than ATP)', 'Type Rating - Practical Test (Other Than ATP)'),
    'A80': ('Type Rating + Category or Class (Other Than ATP)', 'Type Rating and Additional Category or Class - Practical Test (Other Than ATP)'),
    'A81': ('Type Rating (ATP)', 'Type Rating - Practical Test (ATP)'),
    'A82': ('Type Rating + Category or Class (ATP)', 'Type Rating and Additional Category or Class - Practical Test (ATP)'),
}


TITLE_PREFIXES = {
    'A15': 'Student Pilot (Sport or Recreational)',
    'A16': 'Student Pilot (Sport or Recreational)',
    'A23': 'Sport Pilot',
    'A35': 'Recreational Pilot',
    'A49': 'Flight Instructor',
    'A58': 'Sport Pilot Flight Instructor',
}

TITLE_CLARIFIERS = {
    'A09': 'Training and Proficiency',
    'A10': 'Specific Flight Approval',
}


def short_label(kind):
    if kind in TITLE_PREFIXES:
        return f"{TITLE_PREFIXES[kind]} - {title_case(CATALOG[kind]['label'])}"
    if kind in TITLE_CLARIFIERS:
        return f"{title_case(CATALOG[kind]['label'])} - {TITLE_CLARIFIERS[kind]}"
    if kind in PRACTICAL_TESTS:
        return PRACTICAL_TESTS[kind][1]
    if kind in KNOWLEDGE_CERTIFICATES:
        return f'{KNOWLEDGE_CERTIFICATES[kind]} - Aeronautical Knowledge Test'
    return title_case(CATALOG[kind]['label'])


def navigation_label(kind):
    return PRACTICAL_TESTS[kind][0] if kind in PRACTICAL_TESTS else KNOWLEDGE_CERTIFICATES.get(kind) or short_label(kind)


def faa_designator(kind):
    if kind in ('LES', 'GND'):
        return ''
    return 'FAA - A' + CATALOG[kind]['reference'].rsplit(' A.',1)[-1]


def display_label(kind):
    if kind in ('LES', 'GND'):
        return short_label(kind)
    return f'{short_label(kind)} ({faa_designator(kind)})'


CHOICES = [(key,row['label']) for key,row in CATALOG.items()]
FORM_CHOICES = [(key,display_label(key)) for key in CATALOG]
GROUPS = {
    'solo': 'Solo Endorsements',
    'knowledge': 'Knowledge Tests',
    'practical': 'Practical Tests',
    'reviews': 'Reviews and Checks',
    'privileges': 'Aircraft and Operating Privileges',
    'instructor': 'Instructor Qualifications',
    'administrative': 'Administrative',
    'lesson': 'Lesson Details',
}
# Presentation only: retain the catalog's regulatory/test classifications.
REVIEW_KINDS = frozenset(('A18', 'A19', 'A33', 'A64', 'A68', 'BFR', 'A70', 'IPC'))
INSTRUCTOR_KINDS = frozenset(('A49', 'A50', 'A53', 'A54', 'A57', 'A58', 'A59', 'A63', 'A67', 'A90'))
ADMINISTRATIVE_KINDS = frozenset(('A14', 'A87'))


def navigation_group(kind):
    group = CATALOG[kind]['group']
    if group != 'other':
        return group
    if kind in REVIEW_KINDS:
        return 'reviews'
    if kind in INSTRUCTOR_KINDS:
        return 'instructor'
    if kind in ADMINISTRATIVE_KINDS:
        return 'administrative'
    return 'privileges'

VERSION = 'FAA-61-65K-2025-11-14-catalog-v2'
ISSUERS = {
    'faa_asi':'FAA Aviation Safety Inspector',
    'designated_examiner':'Authorized Designated Pilot Examiner',
    'flight_instructor': 'Authorized Flight Instructor',
    'authorized_instructor': 'Authorized Flight or Ground Instructor',
    'ground_instructor':'Authorized Ground Instructor',
    'examiner': 'Authorized Examiner / Evaluator',
    'faa_asi_or_authorized_examiner': 'FAA Aviation Safety Inspector or Authorized Designated Examiner',
    'faa_asi_or_authorized_person': 'FAA Aviation Safety Inspector or Person Authorized by the FAA',
    'qualified_tow_pilot': 'Qualified Tow Pilot Who Conducted the Flights (§61.69)',
    'authorized_experience_verifier': 'Person Authorized to Verify the Experience (§61.52)',
}

PILOT_GRADES = ['Student Pilot','Sport Pilot','Recreational Pilot','Private Pilot','Commercial Pilot','Airline Transport Pilot']


def presentation(kind):
    row=CATALOG[kind]
    dates={'A05':'Night Training Date','A06':'Qualifying Training Date','A07':'Qualifying Training Date',
           'A09':'Training Completion Date','A11':'Training Completion Date','A10':'Planning Review Date'}
    date_label=row.get('date_label') or ('Endorsement Date' if kind in ('A12','A13','A14','A15','A16','A17','A18') else dates.get(kind,'Completion Date'))
    required=kind in ('BFR','IPC') or '{pilot_certificate}' in row['body']
    student=kind in ('A03','A04','A05','A06','A07','A08','A09','A10','A11','A12','A13','A14','A15','A16','A17')
    certificate='Student Pilot Certificate Number' if student else 'Pilot Certificate Number'
    if not required:certificate+=' (Optional)'
    exceptional=row['issuer'] not in ('flight_instructor','ground_instructor','authorized_instructor')
    return {'date_label':date_label,'aircraft_label':row.get('aircraft_label','Aircraft Make and Model'),
        'pilot_certificate_label':certificate,'shows_pilot_grade':row.get('shows_pilot_grade',False),
        'pilot_grade_choices':[[value,value] for value in PILOT_GRADES],
        'signer_section_label':'Certifying Person' if exceptional else 'Instructor',
        'signer_name_label':'Name' if exceptional else 'Instructor Name',
        'signer_certificate_label':'Certificate / Authorization Number' if exceptional else 'Instructor Certificate Number',
        'signer_email_label':'Email' if exceptional else 'Instructor Email',
        'signer_certificate_optional_for': ['faa_asi'] if row.get('issuer_roles') else []}


def signer_date_applies(document):
    if document['kind'] in ('BFR','IPC'):
        return True
    return document.get('details',{}).get('issuer_role')=='flight_instructor' or CATALOG[document['kind']].get('show_optional_signer_date',False)


def field_specs(kind):
    row = CATALOG[kind]
    specs = [dict(field) for field in row['fields']]
    for field in specs:
        if field['label'] in ('Test / Rating Name','Certificate / Test','Type of','Name of the Knowledge Test'):
            field.update(label='Test / Rating Name', placement='test')
            if kind in KNOWLEDGE_CERTIFICATES or kind in ('A20','A30','A37','A39'):
                field['hidden'] = True
    if row['solo'] or row.get('authorization_uses_endorsement_date') or row.get('authorization_training_date_field'):
        specs += [{'name': 'authorization_days', 'label': 'Authorization Duration (Days)', 'type': 'integer', 'required': True, 'initial': 90, 'min_value': 1, 'max_value': 90}]
    if row.get('authorization_when'):
        specs[-1].update(required=False, required_when_visible=True, visible_when=row['authorization_when'])
    if row.get('optional_duration'):
        specs += [{'name':'authorization_days','label':'Authorization Duration (Days, Optional)','type':'integer','required':False,'min_value':1,'max_value':3650}]
    if row['weather']:
        specs += [{'name': 'weather_limitations', 'label': 'Weather Limitations (or No Additional Restrictions)', 'type': 'textarea', 'required': True, 'max_length': 2000}]
    if kind not in ('BFR', 'IPC'):
        roles = row.get('issuer_roles') or (['flight_instructor','ground_instructor'] if row['issuer']=='authorized_instructor' else [row['issuer']])
        specs += [{'name':'issuer_role', 'label':'Instructor Qualification', 'type':'choice', 'required':True,
                   'initial':roles[0], 'hidden':len(roles)==1, 'choices':[[role,ISSUERS[role]] for role in roles]}]
    if row.get('group') == 'solo':
        for spec in specs:
            if spec['name'] in ('authorization_days', 'weather_limitations') or 'weather' in spec['label'].casefold():
                spec['placement'] = 'authorization'
    return specs


def authorization_applies(row, values):
    rule=row.get('authorization_when')
    return not rule or values.get(rule['field']) in rule['values']


def make_field(spec):
    options = {'required': spec.get('required', True), 'label': spec['label']}
    if spec.get('initial') is not None: options['initial'] = spec['initial']
    if spec['type'] == 'decimal':
        from decimal import Decimal
        return forms.DecimalField(**options, decimal_places=1, max_digits=6, min_value=Decimal(spec['min_value']), max_value=Decimal(spec['max_value']))
    if spec['type'] == 'integer':
        return forms.IntegerField(**options, min_value=spec.get('min_value',1), max_value=spec.get('max_value',99999))
    if spec['type'] == 'date':
        from logbook.date_formats import DATE_INPUT_FORMATS
        return forms.DateField(**options, input_formats=DATE_INPUT_FORMATS, widget=NamedDateInput(attrs={'data-date-not-future':'true'} if spec.get('on_or_before_endorsement') else {}, format='%b %d, %Y'))
    if spec['type'] == 'choice':
        choices = spec['choices'] if spec['name']=='issuer_role' else [('', spec['label']), *spec['choices']]
        return forms.ChoiceField(**options, choices=choices, widget=forms.HiddenInput if spec.get('hidden') else forms.Select)
    return forms.CharField(**options, max_length=spec.get('max_length',1000), widget=forms.HiddenInput if spec.get('hidden') else forms.Textarea(attrs={'rows':2}) if spec['type']=='textarea' else forms.TextInput)


def render_body(document, *, partial=False):
    row = CATALOG[document['kind']]
    values = {**document, **document.get('details', {})}
    def parsed_date(value):
        if partial and str(value).startswith('['):
            return None
        return date.fromisoformat(str(value))

    def expires(anchor, days):
        if partial and (anchor is None or str(days).startswith('[')):
            return '[Expiration Date]'
        return display_date(anchor + timedelta(days=int(days)))

    completed = parsed_date(document['completed_date'])
    values['completed_date'] = display_date(completed) if completed else document['completed_date']
    if '{annual_review_date}' in row['body']:
        values['annual_review_date'] = display_date(date(completed.year+1,completed.month,calendar.monthrange(completed.year+1,completed.month)[1])) if completed else '[Annual Review Date]'
    for spec in row['fields']:
        if spec['type'] == 'date' and not (partial and str(values[spec['name']]).startswith('[')): values[spec['name']] = display_date(values[spec['name']])
    if document['kind'] == 'A14':
        number=str(values.get('detail_2') or '').strip()
        values['document_number_clause'] = f' (Document Number {number})' if number else ''
    if row.get('optional_limitations_field'):
        limits=str(values.get(row['optional_limitations_field']) or '').strip().rstrip('. ')
        values['optional_limitations']=f' Limitations: {limits}.' if limits else ''
    body = row['body'].format_map(values)
    body = body.replace(', ,', ',').replace('a instrument ground instructor','an instrument ground instructor')
    # Completion is evidence, not a future-flight authorization date.
    if '{completed_date}' not in row['body']:
        prefix='Endorsement dated' if presentation(document['kind'])['date_label']=='Endorsement Date' else 'Completed on'
        body += f' {prefix} {values["completed_date"]}.'
    if row.get('authorization_uses_endorsement_date'):
        until = expires(completed, values['authorization_days'])
        body += f' Authorization duration: {values["authorization_days"]} days from the endorsement date. Valid through {until}; all other applicable solo requirements and limitations still apply.'
    elif row.get('authorization_training_date_field') and authorization_applies(row,values):
        training=parsed_date(document['details'][row['authorization_training_date_field']])
        until=expires(training, values['authorization_days'])
        body += f' Authorization duration: {values["authorization_days"]} days from qualifying training. Valid through {until}; all other applicable solo requirements and limitations still apply.'
    elif row['solo'] or values.get('authorization_days'):
        until = expires(completed, values['authorization_days'])
        body += f' Authorization duration: {values["authorization_days"]} days. Valid through {until}; applicable training recency limits still apply.'
    if row['weather']:
        body += f' Weather limitations: {values["weather_limitations"].rstrip('. ')}. Applicable regulatory minima and all other limitations still apply.'
    return body


def available_for_new(kind):
    return kind in CATALOG and not CATALOG[kind].get("hidden_from_new", False)


def serialized_catalog(origin):
    return [{**row, 'group':navigation_group(key), 'fields':field_specs(key), 'issuer_label':ISSUERS[row['issuer']]} for key,row in CATALOG.items() if origin in row['origins'] and available_for_new(key)]


def catalog_groups(origin):
    return [{'key':key,'label':label,'entries':[{**row,'group':navigation_group(kind),'label':navigation_label(kind),'faa_designator':faa_designator(kind)} for kind,row in CATALOG.items() if navigation_group(kind)==key and origin in row['origins'] and available_for_new(kind)]} for key,label in GROUPS.items()]
