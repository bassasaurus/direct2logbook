"""Keep the legacy Holding relation consistent with the canonical flight flag."""
def apply_holding_formset(flight, formset):
    flight.hold = any(form.cleaned_data.get('hold') and not form.cleaned_data.get('DELETE')
                      for form in formset.forms if form.cleaned_data)


def mirror_holding(flight):
    # Called inside the flight save transaction. Keep legacy PDF/export readers
    # consistent without inventing holds for untouched historical records.
    from flights.models import Holding
    rows = Holding.objects.filter(flight_object=flight).order_by('pk')
    first = rows.first()
    if first:
        rows.update(hold=bool(flight.hold))
    elif flight.hold:
        Holding.objects.create(flight_object=flight, hold=True)
