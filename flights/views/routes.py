"""Flights HTTP views: routes."""
from logbook.date_formats import display_date
from flights.models import Flight
from django.views.generic.dates import YearArchiveView, MonthArchiveView, DayArchiveView, ArchiveIndexView
from profile.views import ProfileNotActiveMixin
from django.shortcuts import reverse
from accounts.views import LoginRequiredMixin
from flights.map_routes import flight_map_data, map_queryset


class FlightArchive(LoginRequiredMixin, ProfileNotActiveMixin, ArchiveIndexView):
    model = Flight
    date_field = 'date'
    make_object_list = True
    allow_empty = True
    allow_future = False

    def get_queryset(self):
        queryset = map_queryset(Flight.objects.filter(user=self.request.user).exclude(simulator=True))
        return queryset

    def get_context_data(self, **kwargs):
        context = super(FlightArchive, self).get_context_data(**kwargs)
        user = self.request.user
        object_list = self.object_list
        context['flight_map'] = flight_map_data(object_list, user=self.request.user, full_history=True)
        groups = {}
        for flight in object_list:
            groups.setdefault(str(flight.date.year), []).append(str(flight.pk))
        context['flight_map']['groups'] = groups

        context['title'] = "D-> | Routes"
        context['parent_name'] = 'Home'
        context['parent_link'] = reverse('home')
        context['page_title'] = 'Routes'
        context['years'] = Flight.objects.filter(
            user=user).exclude(simulator=True).dates('date', 'year')
        context['months'] = Flight.objects.filter(
            user=user).exclude(simulator=True).dates('date', 'month')
        return context


class FlightArchiveYear(LoginRequiredMixin, ProfileNotActiveMixin, YearArchiveView):
    model = Flight
    date_field = 'date'
    make_object_list = True
    allow_empty = False  # ok since url can't be used until ArchiveIndexView is populated
    allow_future = False

    def get_queryset(self):
        queryset = map_queryset(Flight.objects.filter(user=self.request.user).exclude(simulator=True), with_registration=True)
        return queryset

    def get_context_data(self, **kwargs):
        context = super(FlightArchiveYear, self).get_context_data(**kwargs)
        user = self.request.user
        object_list = self.object_list
        context['year_flights'] = sorted(object_list, key=lambda flight: (flight.date, flight.pk))
        context['flight_map'] = flight_map_data(object_list, user=self.request.user)
        groups = {}
        for flight in object_list:
            groups.setdefault(flight.date.strftime('%m'), []).append(str(flight.pk))
        context['flight_map']['groups'] = groups

        context['title'] = "D-> | Flights by Year"
        context['home_link'] = reverse('home')
        context['parent_name'] = 'Routes'
        context['parent_link'] = reverse('flight_routes')
        context['page_title'] = "Flights by Year"
        context['years'] = Flight.objects.filter(
            user=user).exclude(simulator=True).dates('date', 'year')
        return context


class FlightArchiveMonth(LoginRequiredMixin, ProfileNotActiveMixin, MonthArchiveView):
    model = Flight
    date_field = 'date'
    make_object_list = True
    allow_empty = False  # ok since url can't be used until ArchiveIndexView is populated
    allow_future = False

    def get_queryset(self):
        queryset = map_queryset(Flight.objects.filter(user=self.request.user).exclude(simulator=True), with_registration=True)
        return queryset

    def get_context_data(self, **kwargs):
        context = super(FlightArchiveMonth, self).get_context_data(**kwargs)
        user = self.request.user
        # Reuse the owner-scoped date-filtered queryset that the template renders.
        context['flight_map'] = flight_map_data(self.object_list, user=self.request.user)
        groups = {}
        for flight in self.object_list:
            groups.setdefault(flight.date.isoformat(), []).append(str(flight.pk))
        context['flight_map']['groups'] = groups

        context['title'] = "D-> | Flights by Month"
        context['home_link'] = reverse('home')
        context['parent_name'] = 'Routes'
        context['parent_link'] = reverse('flight_routes')
        context['page_title'] = "Flights by Month"
        context['years'] = Flight.objects.filter(
            user=user).exclude(simulator=True).dates('date', 'year')
        context['months'] = Flight.objects.filter(
            user=user).exclude(simulator=True).dates('date', 'month')
        return context


class FlightArchiveDay(LoginRequiredMixin, ProfileNotActiveMixin, DayArchiveView):
    model = Flight
    date_field = 'date'

    def get_queryset(self):
        return map_queryset(Flight.objects.filter(user=self.request.user).exclude(simulator=True), with_registration=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = context['day']
        month = day.replace(day=1)
        context.update(
            flight_map=flight_map_data(self.object_list, user=self.request.user),
            month=month,
            years=self.get_queryset().dates('date', 'year'),
            title='D-> | Flights by Day',
            page_title=display_date(day),
            home_link=reverse('home'),
            parent_name=month.strftime('%B %Y'),
            parent_link=reverse('flight_by_month', kwargs={
                'year': month.year, 'month': month.strftime('%b').lower(),
            }),
        )
        return context

