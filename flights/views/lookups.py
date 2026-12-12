"""Flights HTTP views: lookups."""
from django.views.decorators.csrf import csrf_exempt
from flights.models import Aircraft, TailNumber
from django.views.generic import View
from profile.views import ProfileNotActiveMixin
from django.http import HttpResponse, JsonResponse
from django.core.cache import cache
from dal import autocomplete
from accounts.views import LoginRequiredMixin
from flights.airport_resolution import resolve_route


@csrf_exempt
def geoJSON_airports_view(request, user_id):
    if request.method == 'GET':
        user = request.user

        user_cache = 'airports_{}'.format(user.id)
        data = cache.get(user_cache)
        return JsonResponse(data, content_type='application/json', safe=False)


@csrf_exempt
def geoJSON_routes_view(request, user_id):
    if request.method == 'GET':
        user = request.user

        user_cache = 'routes_{}'.format(user.id)
        data = cache.get(user_cache)
        return HttpResponse(data, content_type='text/html')


class AircraftAutocomplete(LoginRequiredMixin, autocomplete.Select2QuerySetView):

    def get_results(self, context):
        results = super().get_results(context)
        for result, aircraft in zip(results, context['object_list']):
            result.update(aircraft_category=aircraft.aircraft_category, self_launch_capable=aircraft.self_launch_capable,
                default_crew_role=aircraft.default_crew_role, default_cross_country=aircraft.default_cross_country)
        return results

    def get_queryset(self):
        # Don't forget to filter out results depending on the visitor !
        if not self.request.user.is_authenticated:
            return Aircraft.objects.none()

        user = self.request.user
        qs = Aircraft.objects.filter(user=user)

        if self.q:
            qs = qs.filter(aircraft_type__istartswith=self.q)
        return qs


class TailNumberAutocomplete(LoginRequiredMixin, autocomplete.Select2QuerySetView):

    def get_queryset(self):
        # Don't forget to filter out results depending on the visitor !
        if not self.request.user.is_authenticated:
            return TailNumber.objects.none()

        user = self.request.user
        qs = TailNumber.objects.filter(user=user)

        aircraft_type = self.forwarded.get('aircraft_type', None)

        if self.forwarded.get('require_aircraft') and not aircraft_type:
            return qs.none()
        if aircraft_type:
            qs = qs.filter(aircraft=aircraft_type)

        if self.q:
            qs = qs.filter(registration__istartswith=self.q)

        return qs


class RouteAirportCheck(LoginRequiredMixin, ProfileNotActiveMixin, View):
    def get(self, request):
        route = request.GET.get('route', '')
        if len(route) > 50:
            return JsonResponse({'error': 'Route must be 50 characters or fewer.'}, status=400)
        def airport_data(airport):
            from flights.airport_resolution import airport_choice_label
            return {'id': airport.pk, 'name': airport.name, 'city': airport.city,
                    'state': airport.state, 'country': airport.country, 'icao': airport.icao,
                    'airport_type': airport.airport_type, 'label': airport_choice_label(airport)}
        entries = []
        for item in resolve_route(route):
            entries.append({'position': item['position'], 'code': item['code'],
                            'status': 'unknown' if item['unknown'] else 'ambiguous' if item['needs_confirmation'] else 'recognized',
                            'airport': airport_data(item['airport']) if item['airport'] else None,
                            'candidates': [airport_data(airport) for airport in item['candidates']]})
        response = JsonResponse({'entries': entries})
        response['Cache-Control'] = 'no-store'
        return response

