"""Read-only mobile snapshots of the same summaries displayed on the website."""
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from flights.models import AircraftTotal, AllTotal

SUMMARY_FIELDS = (
    'total_time', 'pilot_in_command', 'second_in_command', 'cross_country',
    'instructor', 'dual', 'solo', 'instrument', 'night', 'simulated_instrument',
    'simulator', 'landings_day', 'landings_night', 'last_flown',
    'last_30', 'last_60', 'last_90', 'last_180', 'last_yr', 'last_2yr', 'ytd',
)


class TotalSummarySerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()

    def get_display_name(self, obj):
        from home.pilot_time import SUMMARY_LABELS
        return SUMMARY_LABELS.get(obj.total, obj.total)

    class Meta:
        model = AllTotal
        fields = ('total', 'display_name', 'landings_total') + SUMMARY_FIELDS


class AircraftSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = AircraftTotal
        fields = ('aircraft_type',) + SUMMARY_FIELDS


class MobileStatsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from flights.rolling_stats import ensure_current_rolling_stats
        ensure_current_rolling_stats(request.user)
        from home.training_programs import training_program_totals
        from home.instrument_credit import instrument_airplane_device_credit
        from home.pilot_time import pilot_time_report
        return Response({
            'instrument_device_credit': instrument_airplane_device_credit(request.user),
            'simulator_program_totals': training_program_totals(request.user),
            'iacra': pilot_time_report(request.user),
            'schema_version': 1,
            'downloaded_at': timezone.now().isoformat(),
            'totals': TotalSummarySerializer(
                AllTotal.objects.filter(user=request.user).order_by('total', 'pk'), many=True).data,
            'aircraft': AircraftSummarySerializer(
                AircraftTotal.objects.filter(user=request.user).order_by('aircraft_type', 'pk'), many=True).data,
        })


class MobileFlightStatisticsView(APIView):
    """Dated-flight analytics shared with Home; existing totals API is unchanged."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from home.statistics import flight_statistics
        try:
            report = flight_statistics(request.user, request.query_params.get('year'))
        except ValueError as error:
            return Response({'detail': str(error)}, status=400)
        report.pop('charts')
        return Response({'schema_version': 1, 'downloaded_at': timezone.now().isoformat(), **report})


class MobileMapReportView(APIView):
    """Only the annual route geometry and aggregates needed for the mobile PNG."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from flights.map_routes import flight_map_data, map_queryset
        from flights.models import Flight

        today = timezone.localdate()
        year = serializers.IntegerField(min_value=1, max_value=today.year).run_validation(
            request.query_params.get('year'))
        flights = Flight.objects.filter(user=request.user, date__year=year, date__lte=today)
        data = flight_map_data(map_queryset(flights.exclude(simulator=True)).order_by('-date', '-pk'),
                               user=request.user)
        airports = []
        for feature in data['airports']['features']:
            props = feature['properties']
            lng, lat = feature['geometry']['coordinates']
            airports.append([lat, lng, props['iata'] or props['icao'] or ''])
        return Response({
            'year': year,
            'stats': data['export_stats'],
            'mileage': {key: data['mileage'][key] for key in ('total_nm', 'unavailable')},
            'routes': list(data['routes'].values()),
            'airports': airports,
        }, headers={'Cache-Control': 'private, no-store'})
