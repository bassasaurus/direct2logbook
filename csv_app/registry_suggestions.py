"""Confirmed registration-to-type mappings, sourced only from our local cache."""
import re

from django import forms
from django.utils import timezone
from logbook.date_formats import display_date
from registry_lookup.models import AircraftRegistryEntry

REGISTRATIONS_PER_PAGE = 50


class RegistryReferenceSelect(forms.Select):
    def __init__(self, *args, suggestions=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.suggestions = suggestions or {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        option['attrs']['data-aircraft-type'] = self.suggestions.get(str(value), '')
        return option


def registration_index(form):
    selected = form['map_2'].value()
    return int(selected) if str(selected).isdigit() and int(selected) < len(form.table.headers) else None


def registration_values(form):
    index = registration_index(form)
    if index is None:
        return []
    values = {}
    native = form.table.suggestions().get('aircraft')
    for line, row in enumerate(form.table.records, 2):
        if line not in form.excluded_lines and any(row) and (native is None or not row[native].strip()):
            value = row[index].strip().upper()
            if value:
                values[value] = values.get(value, 0) + 1
    return sorted(values.items())


def setup(form):
    form.registry_available = registration_index(form) is not None
    form.registry_rows = []
    form.registry_error = ''
    form.fields['map_1'].choices += [('registry', 'Resolve aircraft types in the next step' if form.defer_registry else 'Confirm aircraft types by tailnumber')]
    if form.defer_registry or form['map_1'].value() != 'registry':
        return
    values = registration_values(form)
    form.registry_total = len(values)
    done = set(form.registry_saved.get('by_registration', {})) | set(form.registry_saved.get('excluded_registrations', []))
    form.registry_remaining = [(registration, count) for registration, count in values if registration not in done]
    values = form.registry_remaining[:REGISTRATIONS_PER_PAGE]
    if not values and not done:
        form.registry_error = 'Match a Tailnumber column with missing aircraft types first.'
        return
    # Keep lookup requests bounded. A reused registration can have several
    # candidates; no "current" candidate is automatically treated as historical.
    candidates = {registration: [] for registration, _ in values}
    query = AircraftRegistryEntry.objects.filter(registration__in=candidates).exclude(model='').order_by('registration', 'status', 'model', 'pk')
    for entry in query.iterator(chunk_size=1000):
        if len(candidates[entry.registration]) < 20:
            candidates[entry.registration].append(entry)
    for index, (registration, count) in enumerate(values):
        entries = candidates[registration]
        codes = {str(entry.pk): entry.icao_designator for entry in entries}
        options = [('manual', 'Enter the aircraft type manually')]
        for entry in entries:
            code = codes[str(entry.pk)]
            detail = f'{code or (entry.manufacturer + " " + entry.model)} — {entry.get_status_display()}'
            if entry.deregistered_on:
                detail += f' {display_date(entry.deregistered_on)}'
            if entry.serial_number and code and list(codes.values()).count(code) > 1:
                detail += f' · serial {entry.serial_number}'
            options.append((str(entry.pk), detail))
        initial_entry = entries[0] if len(entries) == 1 else None
        suggested = codes[str(initial_entry.pk)] if initial_entry else ''
        if not re.fullmatch(r'[A-Z0-9-]{1,15}', suggested):
            suggested = ''  # Never truncate a model or invent an ICAO designator.
        reference, designator, confirmation = (f'registry_{index}_{suffix}' for suffix in ('reference', 'type', 'confirmed'))
        form.fields[reference] = forms.ChoiceField(required=False, choices=options,
            initial=str(initial_entry.pk) if initial_entry else 'manual',
            widget=RegistryReferenceSelect(suggestions=codes,
                attrs={'class': 'form-select', 'aria-label': f'{registration}: Registry match'}))
        form.fields[designator] = forms.RegexField(regex=r'^[A-Za-z0-9-]{1,15}$', required=False,
            max_length=15, initial=suggested, label=f'{registration}: Aircraft Type',
            error_messages={'invalid': 'Use 1–15 letters, numbers or hyphens.'},
            widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. C172', 'aria-label': f'{registration}: Aircraft Type'}))
        form.fields[confirmation] = forms.BooleanField(required=False,
            label=f'Confirm this aircraft type for {registration}',
            widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
        exclusion = f'registry_{index}_excluded'
        form.fields[exclusion] = forms.BooleanField(required=False,
            label=f'Exclude all {count} flight{"s" if count != 1 else ""} for {registration}',
            widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'data-registry-exclude': ''}))
        if form[exclusion].value():
            for name in (reference, designator, confirmation):
                form.fields[name].disabled = True
        dates = list(dict.fromkeys(form.mapped_value('date', row).strip() for row in form.table.records
                                  if any(row) and row[registration_index(form)].strip().upper() == registration))
        form.registry_rows.append({'registration': registration, 'count': count, 'entries': {str(item.pk): item for item in entries},
            'reference_name': reference, 'type_name': designator, 'confirm_name': confirmation,
            'exclude_name': exclusion, 'excluded': form[exclusion], 'date_examples': ' · '.join(value for value in dates[:3] if value),
            'multiple_candidates': len(entries) > 1,
            'reference': form[reference], 'aircraft_type': form[designator], 'confirmed': form[confirmation]})


def clean(form):
    if form.registry_error:
        form.add_error('map_1', form.registry_error)
        return None
    mapping = dict(form.registry_saved.get('by_registration', {}))
    confirmations = dict(form.registry_saved.get('confirmations', {}))
    excluded = list(form.registry_saved.get('excluded_registrations', []))
    for row in form.registry_rows:
        registration = row['registration']
        if form.cleaned_data.get(row['exclude_name']):
            excluded.append(registration)
            continue
        designator = form.cleaned_data.get(row['type_name'], '').strip().upper()
        confirmed = form.cleaned_data.get(row['confirm_name'])
        if not designator:
            form.add_error(row['type_name'], 'Enter Aircraft Type.')
        elif not confirmed:
            form.add_error(row['confirm_name'], 'Confirm the aircraft type before continuing.')
        entry = row['entries'].get(form.cleaned_data.get(row['reference_name']))
        mapping[registration] = designator
        confirmations[registration] = {'type': designator, 'confirmed_at': timezone.now().isoformat(),
            'source': entry.source if entry else 'manual', 'model': entry.model if entry else '',
            'icao_designator': entry.icao_designator if entry else '',
            'manufacturer': entry.manufacturer if entry else '', 'status': entry.status if entry else '',
            'snapshot_date': entry.source_updated_at.isoformat() if entry else '',
            'snapshot_digest': entry.snapshot_digest if entry else ''}
    if not mapping:
        form.add_error('map_1', 'Include at least one registration before continuing.')
    remaining = set(registration for registration, _ in form.registry_remaining) - set(mapping) - set(excluded)
    result = {'by_registration': mapping, 'confirmations': confirmations, 'excluded_registrations': excluded}
    native = form.table.suggestions().get('aircraft')
    if native is not None:
        result['source_column'] = native
    if remaining:
        result['pending_registry'] = True
    return result
