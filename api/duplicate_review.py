"""Review same-date, same-directional-route creates without forbidding repeat flights."""
import hashlib
import json
from django.core import signing
from rest_framework.response import Response
from flights.airport_resolution import matching_airports, resolve_route, route_segments
from flights.models import Flight
from api.revisions import flight_revision
from api.serializers import FlightSerializer

SALT = 'mobile-flight-duplicate-review-v1'


def review_duplicates(user, data, token, request):
    route = data.get('route') or ''
    if not route_segments(route):
        return None
    candidates = Flight.objects.filter(user=user, date=data['date'])
    candidates = candidates.filter(simulator=True) if data.get('simulator') else candidates.exclude(simulator=True)
    candidates = list(candidates.select_related('aircraft_type', 'registration').order_by('pk'))
    codes = {code for value in [route, *[flight.route or '' for flight in candidates]] for code in route_segments(value)}
    airports = matching_airports(codes)

    def route_key(value, choices):
        return tuple(('airport', part['airport'].pk) if part['airport'] and not part['needs_confirmation']
                     else ('code', part['code'].upper()) for part in resolve_route(value, choices, airports))

    key = route_key(route, data.get('route_airport_choices'))
    matches = [flight for flight in candidates if route_key(flight.route or '', flight.route_airport_choices) == key]
    if not matches:
        return None
    incoming = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
    snapshot = hashlib.sha256(json.dumps([(flight.pk, flight_revision(flight)) for flight in matches]).encode()).hexdigest()
    expected = {'user': user.pk, 'incoming': incoming, 'matches': snapshot}
    if token:
        try:
            if signing.loads(token, salt=SALT, max_age=86400) == expected:
                return None
        except signing.BadSignature:
            pass
    return Response({'code': 'possible_duplicate',
        'detail': 'A flight with this date and route already exists. Review before keeping both.',
        'possible_duplicates': FlightSerializer(matches[:20], many=True, context={'request': request}).data,
        'duplicate_count': len(matches),
        'duplicate_review_token': signing.dumps(expected, salt=SALT, compress=True)}, status=409)
