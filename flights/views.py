from logbook.date_formats import display_date, parse_date
from datetime import date, datetime
from urllib.parse import urlencode
from django.views.decorators.csrf import csrf_exempt
from flights.models import Flight, Aircraft, TailNumber, Approach, Holding, Imported

from flights.forms import FlightForm, AircraftForm, TailNumberForm, PreviousAircraftTotalsForm, ApproachFormSet, HoldingFormSet
from django.db.models.functions import Length
from django.db.models import CharField

from django.db import transaction

from django.forms import inlineformset_factory

from django.views.generic import View, ListView, CreateView, UpdateView, DetailView, DeleteView
from django.views.generic.dates import YearArchiveView, MonthArchiveView, DayArchiveView, ArchiveIndexView
from profile.views import ProfileNotActiveMixin

from django.http import HttpResponse, JsonResponse, HttpResponseRedirect
from django.shortcuts import render, redirect, reverse, get_object_or_404
from django.urls import reverse_lazy

from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist


from dal import autocomplete
from accounts.views import LoginRequiredMixin
from flights.get_map_data import get_map_data
from flights.map_routes import flight_map_data
from flights.error_checks import flight_error_filter
from flights.forms import AirportConfirmationForm
from flights.airport_resolution import flight_resolution, warning_values, map_values, resolve_route

from django.contrib.auth.mixins import UserPassesTestMixin

from django.contrib import messages

CharField.register_lookup(Length, 'length')


class OwnObjectMixin(ProfileNotActiveMixin):

    def test_func(self):
        obj = self.get_object()
        return obj.user_id == self.request.user.pk and super().test_func()

    def handle_no_permission(self):

        return redirect(reverse('home'))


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


class FlightArchive(LoginRequiredMixin, ProfileNotActiveMixin, ArchiveIndexView):
    model = Flight
    date_field = 'date'
    make_object_list = True
    allow_empty = True
    allow_future = False

    def get_queryset(self):
        queryset = Flight.objects.filter(user=self.request.user).exclude(simulator=True)
        return queryset

    def get_context_data(self, **kwargs):
        context = super(FlightArchive, self).get_context_data(**kwargs)
        user = self.request.user
        object_list = self.object_list.filter(user=user)
        context['flight_map'] = flight_map_data(object_list, user=self.request.user)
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
        queryset = Flight.objects.filter(user=self.request.user).exclude(simulator=True)
        return queryset

    def get_context_data(self, **kwargs):
        context = super(FlightArchiveYear, self).get_context_data(**kwargs)
        user = self.request.user
        object_list = self.object_list.filter(user=user)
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
        queryset = Flight.objects.filter(user=self.request.user).exclude(simulator=True).select_related('registration')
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
        return Flight.objects.filter(user=self.request.user).exclude(simulator=True).select_related('registration')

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


class RemarksList(LoginRequiredMixin, ProfileNotActiveMixin, ListView):
    model = Flight
    template_name = "flights/remarks.html"
    pagninate_by = 30

    def get_queryset(self):
        return Flight.objects.filter(user=self.request.user).order_by('-date')

    def get_context_data(self, **kwargs):
        context = super(RemarksList, self).get_context_data(**kwargs)

        context['title'] = "D-> | Remarks"
        context['page_title'] = "Remarks"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('flight_list')
        context['parent_name'] = 'Logbook'
        return context


class FlightList(LoginRequiredMixin, ProfileNotActiveMixin, ListView):
    model = Flight
    template_name = "flights/flight_list.html"
    paginate_by = 40

    def get(self, request, *args, **kwargs):
        jump = request.GET.get('jump_month', '')
        self.jump_error = ''
        index = request.GET.get('flight_index', '').strip()
        if index:
            target = self.get_queryset().filter(logbook_number=int(index)).first() if index.isascii() and index.isdigit() and len(index) <= 18 else None
            if target:
                return redirect('flight_detail', pk=target.pk)
            self.jump_error = 'No flights found.'
        if jump:
            try:
                selected = date.fromisoformat(jump + '-01') if len(jump) == 7 else parse_date(jump)
            except ValueError:
                self.jump_error = 'Choose a valid month and year.'
            else:
                flights = self.get_queryset()
                target = flights.filter(date__year=selected.year, date__month=selected.month).first()
                if target:
                    position = flights.filter(date__gt=target.date).count()
                    params = {'page': position // self.paginate_by + 1}
                    if request.GET.get('errors') == '1':
                        params['errors'] = '1'
                    return redirect(reverse('flight_list') + '?' + urlencode(params) + '#logbook')
                self.jump_error = 'No flights found.'
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        from django.db.models import Exists, OuterRef
        from endorsement.models import Endorsement
        queryset = Flight.objects.filter(user=self.request.user).annotate(has_signed_lesson=Exists(
            Endorsement.objects.filter(flight_id=OuterRef('pk'), user=self.request.user, kind='LES',
                                       invalidation__isnull=True, replacement__isnull=True)))
        if self.request.GET.get('errors') == '1':
            queryset = queryset.filter(flight_error_filter())
        from .cumulative_hours import with_cumulative_category_hours
        return (with_cumulative_category_hours(queryset)
                .select_related('aircraft_type', 'registration')
                .prefetch_related('approach_set', 'holding_set')
                .order_by('-date', '-logbook_number', '-pk'))

    def get_context_data(self, **kwargs):
        context = super(FlightList, self).get_context_data(**kwargs)

        errors = (Flight.objects.filter(user=self.request.user).filter(flight_error_filter())
                  .select_related('aircraft_type', 'registration').order_by('-date', '-logbook_number', '-pk'))
        context['flight_error_count'] = errors.count()
        context['flight_error_summary'] = errors[:10]
        context['errors_only'] = self.request.GET.get('errors') == '1'

        page = context['page_obj']
        visible_pages = set(page.paginator.get_elided_page_range(page.number, on_each_side=2, on_ends=1))
        from django.db.models import BooleanField, Case, Value, When
        from django.db.models.functions import Trim
        page_records = list(page.paginator.object_list.annotate(
            trimmed_remarks=Trim('remarks'),
            page_has_remarks=Case(When(trimmed_remarks__gt='', then=Value(True)),
                                  default=Value(False), output_field=BooleanField()),
        ).values_list('date', 'page_has_remarks', 'has_signed_lesson'))
        page_links = []
        gap = 0
        in_gap = False
        for number in page.paginator.page_range:
            hidden = number not in visible_pages
            if hidden and not in_gap:
                gap += 1
                page_links.append({'gap_button': gap})
            records = page_records[(number - 1) * self.paginate_by:number * self.paginate_by]
            dates = [record[0] for record in records]
            page_links.append({'number': number, 'gap': gap if hidden else None,
                               'has_remarks': any(record[1] for record in records),
                               'has_lessons': any(record[2] for record in records),
                               'oldest': dates[-1] if dates else None,
                               'newest': dates[0] if dates else None})
            in_gap = hidden
        context['jump_error'] = getattr(self, 'jump_error', '')
        context['jump_month'] = self.request.GET.get('jump_month', '')
        context['logbook_page_links'] = page_links
        context['page_flights'] = list(page.object_list)
        from endorsement.models import Endorsement
        lessons = Endorsement.objects.filter(
            user=self.request.user, kind='LES', flight_id__in=[flight.pk for flight in context['page_flights']],
            invalidation__isnull=True, replacement__isnull=True)
        by_flight = {lesson.flight_id: lesson for lesson in lessons}
        from endorsement.rendering import render_signature
        from .aircraft_classification import summary_key
        for flight in context['page_flights']:
            flight.logbook_classification = summary_key(flight.aircraft_type.aircraft_category, flight.aircraft_type.aircraft_class)
            lesson = by_flight.get(flight.pk)
            flight.logbook_lesson = {'pk': lesson.pk, **lesson.signed_data} if lesson else None
            if flight.logbook_lesson:
                signed = flight.logbook_lesson
                signed['signature_image'] = render_signature(signed['strokes'], signed['aspect_ratio'])
        context['object_list'] = context['page_flights']

        from pdf_output.models import PDFRequest
        context['pdf_request'] = PDFRequest.objects.filter(user=self.request.user).first()
        context['title'] = "D-> | Logbook"
        context['parent_name'] = 'Home'
        context['parent_link'] = reverse('home')
        context['page_title'] = "Logbook"
        return context


class UserOwnedFormViewMixin:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        self._submitted_form = form
        self._original_pk = form.instance.pk
        return form

    def dispatch(self, request, *args, **kwargs):
        if request.method not in ('POST', 'PUT', 'PATCH'):
            return super().dispatch(request, *args, **kwargs)
        from django.db import DatabaseError
        from logbook.db_errors import database_feedback, logger
        try:
            with transaction.atomic():
                return super().dispatch(request, *args, **kwargs)
        except DatabaseError as error:
            logger.exception('Database failure saving logbook form')
            form = getattr(self, '_submitted_form', None)
            if form is None:
                raise
            feedback, status = database_feedback(error, {'imported': 'imported totals'}.get(self.model._meta.model_name, self.model._meta.model_name))
            form.instance.pk = self._original_pk
            self.object = form.instance if self._original_pk else None
            for field, messages in feedback.items():
                for message in messages:
                    form.add_error(field if field in form.fields else None, message)
            context = {'form': form}
            if isinstance(self, FlightCreate):
                context.update(approaches=ApproachFormSet(request.POST), holding=HoldingFormSet(request.POST))
            return self.render_to_response(self.get_context_data(**context), status=status)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs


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
        form.instance.user = self.request.user
        from flights.holding import apply_holding_formset
        apply_holding_formset(form.instance, holding_form)
        self.object = form.save()
        approach_form.instance = self.object
        approach_form.save()
        holding_form.instance = self.object
        holding_form.save()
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
        with transaction.atomic():
            from flights.holding import apply_holding_formset
            apply_holding_formset(form.instance, holding)
            self.object = form.save()
            approaches.instance = self.object
            approaches.save()
            holding.instance = self.object
            holding.save()
        if active_lessons and self.object.endorsements.filter(pk__in=active_lessons, invalidation__isnull=False).exists():
            messages.warning(self.request, 'Signed Lesson Details invalidated. A new signature is required.')

        # The flight was already saved above, including all summary signals.
        return HttpResponseRedirect(self.get_success_url())


class FlightDetail(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DetailView):
    model = Flight
    template_name = 'flights/flight_detail.html'

    def get_context_data(self, **kwargs):
        context = super(FlightDetail, self).get_context_data(**kwargs)
        context['signed_lesson'] = self.object.endorsements.filter(
            kind='LES', user=self.request.user, invalidation__isnull=True, replacement__isnull=True).first()
        user = self.request.user
        queryset = Flight.objects.filter(user=user).filter(pk=self.object.pk)

        get_map_data(queryset, user)
        context['flight_map'] = flight_map_data(queryset, user=self.request.user)

        flight = Flight.objects.filter(user=user).get(pk=self.object.pk)
        earliest = Flight.objects.filter(user=user).earliest('date')
        try:
            next_flight = flight.get_next_by_date(user=user)
        except ObjectDoesNotExist:
            next_flight = flight
        try:
            previous_flight = flight.get_previous_by_date(user=user)
        except ObjectDoesNotExist:
            previous_flight = earliest

        context['next_flight'] = next_flight
        context['previous_flight'] = previous_flight

        context['airport_confirmation_form'] = AirportConfirmationForm(flight=self.object, review=self.request.GET.get('airports') == 'review')
        context['other_flight_errors'] = [message for message in self.object.validation_errors
                                         if message != self.object.duplicate_error]
        context['detail_has_errors'] = self.object.has_errors or context['airport_confirmation_form'].has_unresolved
        from endorsement.models import EndorsementInvitation
        from django.utils import timezone
        context['pending_invitations'] = EndorsementInvitation.objects.filter(
            user=user, flight=self.object, consumed_at__isnull=True,
            revoked_at__isnull=True).order_by('-created_at')
        from flights.lesson_state import pending_lesson_invitations
        context['lesson_signature_pending'] = pending_lesson_invitations(user.pk, self.object.pk).exists()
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

    def get_context_data(self, **kwargs):
        context = super(FlightDelete, self).get_context_data(**kwargs)

        context['title'] = "D-> | Delete Flight"
        context['page_title'] = "Delete"
        context['home_link'] = reverse('home')
        context['parent_link'] = reverse('flight_list')
        context['parent_name'] = 'Logbook'
        return context


class RelatedRecordModalMixin:
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        if request.GET.get('record_modal') == '1':
            response['X-Frame-Options'] = 'SAMEORIGIN'
        return response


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

        flights = Flight.objects.filter(
            user=self.request.user, aircraft_type=self.object)
        user = self.request.user
        get_map_data(flights, user)
        context['flight_map'] = flight_map_data(flights, user=self.request.user)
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


class ProtectedReferenceDeleteView(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DeleteView):
    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        can_delete = self.object.can_delete()
        return self.render_to_response(
            self.get_context_data(can_delete=can_delete),
            status=200 if can_delete else 409,
        )

    def form_valid(self, form):
        return self.delete(self.request)

    @transaction.atomic
    def delete(self, request, *args, **kwargs):
        self.object = self.get_object(self.get_queryset().select_for_update())
        if not self.object.can_delete():
            return self.render_to_response(self.get_context_data(can_delete=False), status=409)
        success_url = self.get_success_url()
        self.object.delete()
        return HttpResponseRedirect(success_url)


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


# ------------------TailNumber CRUD----------------------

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
            user=user).filter(registration=self.object)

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
