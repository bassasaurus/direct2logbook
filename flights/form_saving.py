"""Translate validated ModelForms into the shared flight writer's input."""
from .holding import apply_holding_formset
from .saving import create_flight, update_flight


def _related_changes(formset):
    rows = formset.save(commit=False)
    changes = []
    for row in rows:
        values = {field.name: getattr(row, field.name) for field in row._meta.fields
                  if field.name not in ('id', 'flight_object')}
        if row.pk:
            values['id'] = row.pk
        changes.append(values)
    return changes, [row.pk for row in formset.deleted_objects]


def save_flight_form(*, user, form, approaches, holding):
    flight = form.save(commit=False)
    apply_holding_formset(flight, holding)
    # Include values prepared by ModelForm.save(), such as airport choices.
    values = {field.name: getattr(flight, field.name) for field in flight._meta.fields
              if field.name not in ('id', 'user', 'logbook_number')}
    approach_changes, deleted_approaches = _related_changes(approaches)
    holding_changes, deleted_holding = _related_changes(holding)
    if flight._state.adding:
        saved = create_flight(user=user, values=values, approaches=approach_changes, holding=holding_changes)
    else:
        saved = update_flight(user=user, flight_id=flight.pk, values=values,
            approaches=approach_changes, deleted_approach_ids=deleted_approaches,
            holding=holding_changes, deleted_holding_ids=deleted_holding)
    form.instance = saved
    return saved
