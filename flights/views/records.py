"""Flights HTTP views: records."""
from flights.models import Flight, Holding
from flights.forms import FlightForm, ApproachFormSet, HoldingFormSet
from django.db import transaction
from django.forms import inlineformset_factory
from django.views.generic import View, CreateView, UpdateView, DetailView, DeleteView
from profile.views import ProfileNotActiveMixin
from django.http import HttpResponseRedirect
from django.shortcuts import render, redirect, reverse, get_object_or_404
from django.urls import reverse_lazy
from django.core.exceptions import ObjectDoesNotExist
from accounts.views import LoginRequiredMixin
from flights.map_routes import flight_map_data
from flights.forms import AirportConfirmationForm
from flights.airport_resolution import flight_resolution, warning_values, map_values
from django.contrib import messages
from .common import OwnObjectMixin
from .common import UserOwnedFormViewMixin


class FlightCreate(LoginRequiredMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, CreateView):
    model = Flight
    form_class = FlightForm
    template_name = 'flights/flight_create_form.html'

    def get(self, request, *args, **kwargs):
        """
        Handles GET requests and instantiates blank versions of the form
        and its inline formsets.
        """
        self.object = None
        form_class = self.get_form_class()
        form = self.get_form(form_class)
        approach_form = ApproachFormSet()
        holding_form = HoldingFormSet()
        return self.render_to_response(
            self.get_context_data(form=form,
                                  approaches=approach_form,
                                  holding=holding_form))

    def post(self, request, *args, **kwargs):
        """
        Handles POST requests, instantiating a form instance and its inline
        formsets with the passed POST variables and then checking them for
        validity.
        """
        self.object = None
        if request.POST.get('after_save') == 'lesson':
            from flights.lesson_state import dual_lesson_values
            request.POST = request.POST.copy()
            for name, value in dual_lesson_values({}).items():
                request.POST[name] = 'on' if value else ''
        form_class = self.get_form_class()
        form = self.get_form(form_class)
        approach_form = ApproachFormSet(self.request.POST)
        holding_form = HoldingFormSet(self.request.POST)
        if (form.is_valid() and approach_form.is_valid() and holding_form.is_valid()):
            return self.form_valid(form, approach_form, holding_form)
        else:
            return self.form_invalid(form, approach_form, holding_form)

    @transaction.atomic
    def form_valid(self, form, approach_form, holding_form):
        """Save the flight and both inline formsets as one unit."""
        from flights.form_saving import save_flight_form
        self.object = save_flight_form(user=self.request.user, form=form,
            approaches=approach_form, holding=holding_form)
        if self.object.dual or self.request.POST.get('after_save') == 'lesson':
            return HttpResponseRedirect(reverse('endorsement_create', args=[self.object.pk]))
        return HttpResponseRedirect(self.get_success_url())

    def form_invalid(self, form, approach_form, holding_form):
        """
        Called if a form is invalid. Re-renders the context data with the
        data-filled forms and errors.
        """
        return self.render_to_response(
            self.get_context_data(form=form,
                                  approaches=approach_form,
                                  holding=holding_form))

    def get_context_data(self, **kwargs):
        context = super(FlightCreate, self).get_context_data(**kwargs)

        context['title'] = "D-> | New Flight"
        context['parent_name'] = 'Logbook'
        context['parent_link'] = reverse('flight_list')
        context['home_link'] = reverse('home')
        context['page_title'] = "New Flight"
        return context


class FlightUpdate(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, UserOwnedFormViewMixin, UpdateView):
    model = Flight
    form_class = FlightForm
    template_name = 'flights/flight_update_form.html'

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.get_lesson_correction()
        if self.object.has_signed_lesson:
            from flights.lesson_lock import LOCK_MESSAGE
            messages.info(request, LOCK_MESSAGE)
            return HttpResponseRedirect(self.object.get_absolute_url())
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.get_lesson_correction()
        if self.object.has_signed_lesson:
            from flights.lesson_lock import LOCK_MESSAGE
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden(LOCK_MESSAGE)
        return super().post(request, *args, **kwargs)


    def get_lesson_correction(self):
        key = self.request.GET.get('lesson_correction')
        if not key:
            return None
        from django.shortcuts import get_object_or_404
        from endorsement.models import Endorsement
        return get_object_or_404(Endorsement, pk=key if key.isdecimal() else None,
            user=self.request.user, flight=self.object, kind='LES',
            invalidation__isnull=False, replacement__isnull=True)

    def get_success_url(self):
        original = self.get_lesson_correction()
        if original:
            return reverse('endorsement_correct', args=[original.pk])
        if self.object.lesson_required:
            return reverse('endorsement_create', args=[self.object.pk])
        return super().get_success_url()

    def get_context_data(self, **kwargs):
        context = super(FlightUpdate, self).get_context_data(**kwargs)
        HoldingFormSet = inlineformset_factory(
            Flight, Holding, fields=('hold',), max_num=1, extra=1)

        if self.request.POST:
            # Create a formset instance to edit an existing model object,
            # but use POST data to populate the formset.
            context['approaches'] = ApproachFormSet(
                self.request.POST, instance=self.get_object())
            context['holding'] = HoldingFormSet(
                self.request.POST, instance=self.get_object())

        else:
            # Create a formset with the data from model object and add it to context
            context['approaches'] = ApproachFormSet(instance=self.get_object())
            context['holding'] = HoldingFormSet(instance=self.get_object(),
                initial=[{'hold': bool(self.object.hold)}] if not self.object.holding_set.exists() else None)

        context['airport_confirmation_form'] = AirportConfirmationForm(flight=self.get_object(), review=self.request.GET.get('airports') == 'review')
        context['signed_lesson_warning'] = self.object.endorsements.filter(
            kind='LES', invalidation__isnull=True, replacement__isnull=True).exists()
        context['lesson_correction'] = self.get_lesson_correction()
        context['title'] = "D-> | Update Flight"
        context['parent_name'] = 'Logbook'
        context['parent_link'] = reverse('flight_list')
        context['page_title'] = "Update Flight"
        return context

    def form_valid(self, form):
        context = self.get_context_data()
        approaches = context['approaches']
        holding = context['holding']
        approaches_valid = approaches.is_valid()
        holding_valid = holding.is_valid()
        if not (approaches_valid and holding_valid):
            return self.render_to_response(context)
        active_lessons = list(self.object.endorsements.filter(
            kind='LES', invalidation__isnull=True, replacement__isnull=True).values_list('pk', flat=True))
        from flights.form_saving import save_flight_form
        from flights.saving import SignedLessonLocked
        try:
            self.object = save_flight_form(user=self.request.user, form=form,
                approaches=approaches, holding=holding)
        except SignedLessonLocked as error:
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden(error.messages[0])
        if active_lessons and self.object.endorsements.filter(pk__in=active_lessons, invalidation__isnull=False).exists():
            messages.warning(self.request, 'Signed Lesson Details invalidated. A new signature is required.')

        # The flight was already saved above, including all summary signals.
        return HttpResponseRedirect(self.get_success_url())


class FlightDetail(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DetailView):
    model = Flight
    template_name = 'flights/flight_detail.html'

    def get_queryset(self):
        from flights.lesson_state import with_lesson_state
        return with_lesson_state(super().get_queryset().select_related(
            'aircraft_type', 'registration').prefetch_related('approach_set'))

    def get_object(self, queryset=None):
        # Permission checks and DetailView.get share this request-owned object.
        if not hasattr(self, '_detail_flight'):
            self._detail_flight = super().get_object(queryset)
        return self._detail_flight

    def get_context_data(self, **kwargs):
        context = super(FlightDetail, self).get_context_data(**kwargs)
        context['signed_lesson'] = self.object.endorsements.filter(
            kind='LES', user=self.request.user, invalidation__isnull=True, replacement__isnull=True).first()
        user = self.request.user
        flight = self.object
        context['flight_map'] = flight_map_data([flight], user=user)
        try:
            next_flight = flight.get_next_by_date(user=user)
        except ObjectDoesNotExist:
            next_flight = flight
        try:
            previous_flight = flight.get_previous_by_date(user=user)
        except ObjectDoesNotExist:
            previous_flight = Flight.objects.filter(user=user).earliest('date')

        context['next_flight'] = next_flight
        context['previous_flight'] = previous_flight

        context['airport_confirmation_form'] = AirportConfirmationForm(flight=self.object, review=self.request.GET.get('airports') == 'review')
        from flights.route_flags import flight_route_flags
        context['route_airports'] = flight_route_flags(self.object)
        context['other_flight_errors'] = [message for message in self.object.validation_errors
                                         if message != self.object.duplicate_error]
        context['detail_has_errors'] = self.object.has_errors or context['airport_confirmation_form'].has_unresolved
        from endorsement.models import EndorsementInvitation
        from django.utils import timezone
        context['pending_invitations'] = EndorsementInvitation.objects.filter(
            user=user, flight=self.object, consumed_at__isnull=True,
            revoked_at__isnull=True).order_by('-created_at')
        context['lesson_signature_pending'] = flight.lesson_signature_pending
        context['lesson_history'] = self.object.endorsements.filter(kind='LES').exclude(
            pk=context['signed_lesson'].pk if context['signed_lesson'] else None
        ).select_related('invalidation', 'replacement').order_by('-created_at', '-pk')
        context['title'] = "D-> | Flight Detail"
        context['page_title'] = "Detail"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('flight_list')
        context['parent_name'] = 'Logbook'

        return context


class ConfirmFlightAirports(LoginRequiredMixin, ProfileNotActiveMixin, View):
    def post(self, request, pk):
        with transaction.atomic():
            from django.contrib.auth import get_user_model
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            flight = get_object_or_404(Flight.objects.select_for_update().filter(user=request.user), pk=pk)
            form = AirportConfirmationForm(request.POST, flight=flight,
                review=request.POST.get('review', '').lower() in ('true', '1', 'on'))
            if not form.is_valid():
                return render(request, 'flights/confirm_airports.html',
                              {'flight': flight, 'airport_confirmation_form': form}, status=400)
            flight.route_airport_choices = form.selections()
            resolution = flight_resolution(flight)
            values = {**warning_values(resolution), **map_values(resolution),
                      'route_airport_choices': flight.route_airport_choices}
            Flight.objects.filter(pk=flight.pk, user=request.user).update(**values)
        messages.success(request, 'Airport choices saved. Your route text is unchanged.')
        return redirect('flight_detail', pk=flight.pk)


class FlightDelete(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DeleteView):
    model = Flight
    template_name = 'flights/flight_delete.html'
    success_url = reverse_lazy('flight_list')

    def form_valid(self, form):
        from flights.saving import delete_flight
        success_url = self.get_success_url()
        delete_flight(user=self.request.user, flight_id=self.object.pk)
        return HttpResponseRedirect(success_url)

    def get_context_data(self, **kwargs):
        context = super(FlightDelete, self).get_context_data(**kwargs)

        context['title'] = "D-> | Delete Flight"
        context['page_title'] = "Delete"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('flight_list')
        context['parent_name'] = 'Logbook'
        return context

