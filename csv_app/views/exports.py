"""CSV download and import-template HTTP responses."""
import csv
from django.http import HttpResponse
from flights.models import Flight
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET
from ..export_columns import EXTRA_FLIGHT_FIELDS, EXPORT_ONLY_HEADERS
from ..validation import OPTIONAL_HEADERS
from ..validation import HEADERS


@login_required
@require_GET
def csv_download_view(request):
    user = request.user
    # Create the HttpResponse object with the appropriate CSV header.

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="{}_{}_logbook.csv"'.format(
        user.first_name, user.last_name)

    flights = (Flight.objects.filter(user=user)
               .select_related('aircraft_type', 'registration')
               .prefetch_related('approach_set', 'holding_set'))
    from csv_app.approaches import format_approaches
    writer = csv.writer(response)
    writer.writerow([
        'date',
        'aircraft',
        'registration',
        'route',
        'duration',
        'pilot in command',
        'second in command',
        'cross country',
        'night',
        'instrument',
        'approaches',
        'day landing',
        'night landing',
        'simulated instrument',
        'instructor',
        'dual',
        'solo',
        'simulator',
        'remarks',
        *OPTIONAL_HEADERS,
        *EXPORT_ONLY_HEADERS,
    ])

    for flight in flights:
        approaches = list(flight.approach_set.all())
        extra_values = [getattr(flight, name) for name in EXTRA_FLIGHT_FIELDS]

        pic = flight.duration if flight.pilot_in_command else 0

        sic = flight.duration if flight.second_in_command else 0

        xc = flight.duration if flight.cross_country else 0

        if not flight.night:
            night = 0
        else:
            night = flight.night

        if not flight.instrument:
            ifr = 0
        else:
            ifr = flight.instrument

        if not flight.landings_day:
            day_ldg = 0
        else:
            day_ldg = flight.landings_day

        if not flight.landings_night:
            night_ldg = 0
        else:
            night_ldg = flight.landings_night

        if not flight.simulated_instrument:
            sim_inst = 0
        else:
            sim_inst = flight.simulated_instrument

        cfi = flight.duration if flight.instructor else 0

        dual = flight.duration if flight.dual else 0

        solo = flight.duration if flight.solo else 0

        if not flight.simulator:
            sim = 0
        else:
            sim = flight.duration

        writer.writerow([
            str(flight.date),
            str(flight.aircraft_type),
            str(flight.registration or ''),
            str(flight.route),
            flight.duration,
            pic,
            sic,
            xc,
            night,
            ifr,
            sum(item.number or 0 for item in approaches),
            day_ldg,
            night_ldg,
            sim_inst,
            cfi,
            dual,
            solo,
            sim,
            flight.remarks,
            flight.device_type, flight.device_id, flight.atd_type,
            int(flight.instrument_credit_eligible), flight.launch_method,
            'Yes' if flight.hold or any(item.hold for item in flight.holding_set.all()) else 'No',
            format_approaches([{'approach_type':item.approach_type, 'number':item.number, 'airport':item.airport, 'runway':item.runway} for item in approaches if item.number]),
            '' if flight.night_full_stop_count is None else flight.night_full_stop_count,
            flight.operating_rule,
            *extra_values,
        ])

    return response


@login_required
@require_GET
def csv_template_view(request):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="direct2logbook-import-template.csv"'
    writer = csv.writer(response)
    writer.writerow(HEADERS + OPTIONAL_HEADERS)
    writer.writerow(['2026-11-26', 'C172', 'N12345', 'KIAH-KCLL', '1.5', '1.5', '0', '1.5',
                     '0', '0', '0', '1', '0', '0', '0', '0', '0', '0', '', '', '', '', '0', '', 'No', '', '', '91'])
    return response
