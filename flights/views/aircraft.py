"""Flights HTTP views: aircraft."""
from flights.models import Flight, Aircraft, TailNumber, Imported
from flights.forms import AircraftForm, TailNumberForm
from django.db import transaction
from django.views.generic import CreateView, UpdateView, DetailView
from profile.views import ProfileNotActiveMixin
from django.shortcuts import render, reverse
from django.urls import reverse_lazy
from accounts.views import LoginRequiredMixin
from flights.map_routes import flight_map_data, map_queryset
from .common import OwnObjectMixin
from .common import UserOwnedFormViewMixin
from .common import RelatedRecordModalMixin
from .common import ProtectedReferenceDeleteView


class AircraftCreate(RelatedRecordModalMixin, LoginRequiredMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, CreateView):
    model = Aircraft
    form_class = AircraftForm
    template_name = "aircraft/aircraft_create_form.html"
    success_url = reverse_lazy('aircraft_list')

    def form_valid(self, form):
        object = form.save(commit=False)
        object.user = self.request.user
        response = super(AircraftCreate, self).form_valid(form)
        if self.request.GET.get('record_modal') == '1':
            return render(self.request, 'blocks/record_modal_saved.html', {'created_record':
                {'kind':'aircraft', 'id':self.object.pk, 'label':str(self.object)}})
        return response

    def get_context_data(self, **kwargs):

        context = super(AircraftCreate, self).get_context_data(**kwargs)
        context['title'] = "D-> | New Aircraft"

        context['home_link'] = reverse('home')
        context['page_title'] = "New Aircraft"
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        context['record_modal'] = self.request.GET.get('record_modal') == '1'
        return context


class AircraftUpdate(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, UpdateView):
    model = Aircraft
    form_class = AircraftForm
    template_name = 'aircraft/aircraft_update_form.html'
    success_url = reverse_lazy('aircraft_list')

    @transaction.atomic
    def form_valid(self, form):
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super(AircraftUpdate, self).get_context_data(**kwargs)

        context['title'] = "D-> | Update " + str(self.object)
        context['page_title'] = "Update " + str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context


class AircraftDetail(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DetailView):
    model = Aircraft
    form = TailNumberForm
    template_name = 'aircraft/aircraft_detail.html'

    def get_context_data(self, **kwargs):
        context = super(AircraftDetail, self).get_context_data(**kwargs)
        from api.revisions import aircraft_revision
        context['flight_defaults'] = {'default_crew_role': self.object.default_crew_role,
            'default_cross_country': self.object.default_cross_country, 'revision': aircraft_revision(self.object)}
        context['can_delete'] = self.object.can_delete()
        context['tailnumbers'] = TailNumber.objects.filter(
            user=self.request.user, aircraft=self.object)

        flights = map_queryset(Flight.objects.filter(
            user=self.request.user, aircraft_type=self.object))
        user = self.request.user
        context['flight_map'] = flight_map_data(flights, user=self.request.user)
        groups = {}
        for flight in flights:
            if flight.registration_id and str(flight.pk) in context['flight_map']['routes']:
                groups.setdefault(str(flight.registration_id), []).append(str(flight.pk))
        context['flight_map']['groups'] = groups
        context['flights'] = flights

        if Imported.objects.filter(user=user).filter(aircraft_type=self.object).exists():
            context['is_imported'] = True
        else:
            context['is_imported'] = False

        context['detail_has_errors'] = False
        context['title'] = "D-> | " + str(self.object)
        context['page_title'] = str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context


class AircraftDelete(ProtectedReferenceDeleteView):
    model = Aircraft
    template_name = 'aircraft/aircraft_delete.html'
    success_url = reverse_lazy('aircraft_list')

    def get_context_data(self, **kwargs):
        context = super(AircraftDelete, self).get_context_data(**kwargs)

        context['title'] = "D-> | " + str(self.object)
        context['page_title'] = "Delete " + str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context

