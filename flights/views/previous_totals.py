"""Flights HTTP views: previous totals."""
from flights.models import Imported
from flights.forms import PreviousAircraftTotalsForm
from django.db import transaction
from django.views.generic import ListView, CreateView, UpdateView, DetailView, DeleteView
from profile.views import ProfileNotActiveMixin
from django.shortcuts import reverse
from django.urls import reverse_lazy
from accounts.views import LoginRequiredMixin
from .common import OwnObjectMixin
from .common import UserOwnedFormViewMixin


class ImportedListView(LoginRequiredMixin, ProfileNotActiveMixin, ListView):
    model = Imported
    template_name = 'imported/imported_list.html'
    context_object_name = 'imported'

    def get_queryset(self):
        return Imported.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "D-> | Previous Aircraft Totals"
        context['page_title'] = "Previous Aircraft Totals"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('aircraft_list')
        context['parent_name'] = 'Aircraft'
        return context


class PreviousAircraftTotalsWriteMixin:
    def post(self, request, *args, **kwargs):
        from django.contrib.auth import get_user_model
        with transaction.atomic():
            # Serialize balance edits so two submissions cannot both pass the duplicate check.
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            return super().post(request, *args, **kwargs)


class ImportedCreateView(LoginRequiredMixin, ProfileNotActiveMixin, PreviousAircraftTotalsWriteMixin, UserOwnedFormViewMixin, CreateView):
    model = Imported
    form_class = PreviousAircraftTotalsForm
    template_name = 'imported/imported_create.html'
    success_url = reverse_lazy('imported_list')

    def form_valid(self, form):
        object = form.save(commit=False)
        object.user = self.request.user
        return super(ImportedCreateView, self).form_valid(form)

    def get_context_data(self, **kwargs):
        context = super(ImportedCreateView,
                        self).get_context_data(**kwargs)

        context['title'] = "D-> | Add Previous Aircraft Totals"
        context['page_title'] = "Add Previous Aircraft Totals"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('imported_list')
        context['parent_name'] = 'Previous Aircraft Totals'
        return context


class ImportedUpdateView(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, PreviousAircraftTotalsWriteMixin, UserOwnedFormViewMixin, UpdateView):
    model = Imported
    form_class = PreviousAircraftTotalsForm
    template_name = 'imported/imported_update.html'
    success_url = reverse_lazy('imported_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['title'] = "D-> | Previous Aircraft Totals"
        context['page_title'] = "Previous Aircraft Totals"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('imported_list')
        context['parent_name'] = 'Previous Aircraft Totals'
        return context


class ImportedDetailView(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DetailView):
    model = Imported
    template_name = 'imported/imported_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['title'] = "D-> | Previous Aircraft Totals"
        context['page_title'] = "Previous Aircraft Totals"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('imported_list')
        context['parent_name'] = 'Previous Aircraft Totals'
        return context


class ImportedDeleteView(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DeleteView):
    model = Imported
    template_name = 'imported/imported_delete.html'
    success_url = reverse_lazy('imported_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['title'] = "D-> | Delete Previous Aircraft Totals"
        context['page_title'] = "Delete Previous Aircraft Totals"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('imported_list')
        context['parent_name'] = 'Previous Aircraft Totals'
        return context

