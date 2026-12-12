"""Flights HTTP views: logbook."""
from logbook.date_formats import parse_date
from datetime import date
from urllib.parse import urlencode
from flights.models import Flight
from django.views.generic import ListView
from profile.views import ProfileNotActiveMixin
from django.shortcuts import redirect, reverse
from accounts.views import LoginRequiredMixin
from flights.error_checks import flight_error_filter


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
        from ..cumulative_hours import with_cumulative_category_hours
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
        from ..aircraft_classification import summary_key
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

