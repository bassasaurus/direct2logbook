"""Flights HTTP views: tailnumbers."""
from flights.models import Flight, Aircraft, TailNumber, Imported
from flights.forms import TailNumberForm
from django.views.generic import ListView, CreateView, UpdateView, DetailView
from profile.views import ProfileNotActiveMixin
from django.shortcuts import render, reverse
from django.urls import reverse_lazy
from accounts.views import LoginRequiredMixin
from flights.map_routes import flight_map_data
from .common import OwnObjectMixin
from .common import UserOwnedFormViewMixin
from .common import RelatedRecordModalMixin
from .common import ProtectedReferenceDeleteView


class TailNumberList(LoginRequiredMixin, ProfileNotActiveMixin, ListView):
    model = TailNumber
    template_name = "tailnumbers/tailnumber_list.html"
    context_object_name = 'tailnumbers'

    def get_queryset(self):
        return TailNumber.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super(TailNumberList, self).get_context_data(**kwargs)

        user = self.request.user

        # Include types without tailnumbers (including simulator-only aircraft).
        aircraft = list(Aircraft.objects.filter(user=user).order_by('aircraft_type', 'pk'))
        tails = list(context['tailnumbers'].select_related('aircraft'))
        by_type = {item.pk: [] for item in aircraft}
        for tail in tails:
            by_type[tail.aircraft_id].append(tail)
        imported = list(Imported.objects.filter(user=user).select_related('aircraft_type'))
        imported_types = {item.aircraft_type_id for item in imported}
        simulator_types = set(Flight.objects.filter(user=user, simulator=True).values_list('aircraft_type_id', flat=True))
        context['aircraft_groups'] = [{'grouper': item, 'list': by_type[item.pk]} for item in aircraft]
        context['aircraft_needs_tailnumber'] = [item for item in aircraft
            if not by_type[item.pk] and item.pk not in imported_types and item.pk not in simulator_types]
        context['new_user_aircraft'] = not aircraft
        context['new_user_tailnumber'] = not tails
        context['new_user_flight'] = not Flight.objects.filter(user=user).exists()
        context['imported'] = imported
        from api.aircraft_default import default_aircraft_record
        context['default_aircraft_record'] = default_aircraft_record(user)

        context['title'] = "D-> | Aircraft"
        context['parent_name'] = 'Home'
        context['parent_link'] = reverse('home')
        context['page_title'] = "Aircraft"
        return context


class TailNumberCreate(RelatedRecordModalMixin, LoginRequiredMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, CreateView):
    model = TailNumber
    form_class = TailNumberForm
    template_name = "tailnumbers/tailnumber_create_form.html"

    def get_initial(self):
        initial = super().get_initial()
        aircraft = Aircraft.objects.filter(user=self.request.user, pk=self.request.GET.get('aircraft')).first() if self.request.GET.get('aircraft', '').isdigit() else None
        if aircraft:
            initial['aircraft'] = aircraft
        return initial

    def get_context_data(self, **kwargs):
        context = super(TailNumberCreate, self).get_context_data(**kwargs)

        context['title'] = "D-> | New TailNumber"
        context['page_title'] = "New Tailnumber"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        context['record_modal'] = self.request.GET.get('record_modal') == '1'
        return context

    def form_valid(self, form):
        form.instance.user = self.request.user
        response = super(TailNumberCreate, self).form_valid(form)
        if self.request.GET.get('record_modal') == '1':
            return render(self.request, 'blocks/record_modal_saved.html', {'created_record':
                {'kind':'tailnumber', 'id':self.object.pk, 'label':str(self.object),
                 'aircraft':self.object.aircraft_id, 'aircraft_label':str(self.object.aircraft)}})
        return response


class TailNumberUpdate(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, UpdateView):
    model = TailNumber
    form_class = TailNumberForm
    template_name = 'tailnumbers/tailnumber_update_form.html'

    def get_context_data(self, **kwargs):
        context = super(TailNumberUpdate, self).get_context_data(**kwargs)

        context['title'] = "D-> | Update " + str(self.object)
        context['page_title'] = "Update " + str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context


class TailNumberDetail(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DetailView):
    model = TailNumber
    template_name = 'tailnumbers/tailnumber_detail.html'

    def get_context_data(self, **kwargs):
        tailnumber = self.object
        user = self.request.user
        flights = Flight.objects.filter(
            user=user).filter(registration=self.object).select_related("aircraft_type")

        context = super(TailNumberDetail, self).get_context_data(**kwargs)
        context['can_delete'] = tailnumber.can_delete()

        if len(Aircraft.objects.filter(user=user).all()) == 0:
            context['new_user_aircraft'] = True
        else:
            context['new_user_aircraft'] = False

        if len(TailNumber.objects.filter(user=user).all()) == 0:
            context['new_user_tailnumber'] = True
        else:
            context['new_user_tailnumber'] = False

        if len(Flight.objects.filter(user=user).all()) == 0:
            context['new_user_flight'] = True
        else:
            context['new_user_flight'] = False

        context['detail_has_errors'] = False
        context['title'] = "D-> | " + str(self.object)
        context['page_title'] = str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        context['child_name'] = tailnumber.aircraft
        context['child_link'] = reverse('aircraft_detail', args=[
                                        self.object.aircraft.pk])
        context['flight_map'] = flight_map_data(flights, user=self.request.user)
        context['flights'] = flights
        return context


class TailNumberDelete(ProtectedReferenceDeleteView):
    model = TailNumber
    template_name = 'tailnumbers/tailnumber_delete.html'
    success_url = reverse_lazy('aircraft_list')

    def get_context_data(self, **kwargs):
        context = super(TailNumberDelete, self).get_context_data(**kwargs)

        context['title'] = "D-> | Delete " + str(self.object)
        context['page_title'] = "Delete " + str(self.object)
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context

