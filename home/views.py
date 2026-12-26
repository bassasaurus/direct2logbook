from flights.models import (
    Flight, TailNumber, Aircraft, AllTotal, Imported, AircraftTotal,
    Regs, Weight, AircraftAttributeTotal, Power)
from accounts.views import LoginRequiredMixin
from profile.views import ProfileNotActiveMixin
from django.views.generic import TemplateView
import datetime
from decimal import Decimal
from .reminders import medical_expiration_alert, ordered_reminders, reminder_rows, reminder_groups
from .currency import instrument_recency, instrument_recency_categories, instrument_currency_notice
from .flight_reviews import flight_review_currency
from .currency import (
    amel_vfr_day, amel_vfr_night, asel_vfr_day, asel_vfr_night,
    ases_vfr_day, ases_vfr_night, ames_vfr_day, ames_vfr_night,
    helo_vfr_day, helo_vfr_night, gyro_vfr_day, gyro_vfr_night,
    medical_expiry_date, type_currency)
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Q, Sum, F, Exists, OuterRef
from django.shortcuts import render, redirect


def index_view(request):
    context = {
        'title': 'D-> | Direct2Logbook'
    }
    if request.user.is_authenticated:
        return redirect('home')
    else:
        return render(request, 'home/index.html', context)


class HomeView(LoginRequiredMixin, ProfileNotActiveMixin, TemplateView):  # ProfileNotActiveMixin
    template_name = 'home/home.html'

    def get_context_data(self, **kwargs):
        user = self.request.user
        from flights.rolling_stats import ensure_current_rolling_stats
        if not getattr(self.request.user, 'is_impersonate', False):
            ensure_current_rolling_stats(user)
        context = super(HomeView, self).get_context_data(**kwargs)

        context['reminders'] = reminder_rows(user, include_saved=True, respect_dismissal=True, include_all_milestones=True)

        context['flight_review_currency'] = flight_review_currency(user)

        context['recent'] = Flight.objects.filter(
            user=user).select_related('aircraft_type').order_by('-date', '-pk')[:8]

        # Check all aircraft in one query instead of two lookups per aircraft.
        aircraft_list = list(Aircraft.objects.filter(user=user).annotate(
            has_tailnumber=Exists(TailNumber.objects.filter(user=user, aircraft_id=OuterRef('pk'))),
            has_imported=Exists(Imported.objects.filter(user=user, aircraft_type_id=OuterRef('pk'))),
        ).filter(has_tailnumber=False, has_imported=False))
        if aircraft_list:
            context['aircraft_needs_tailnumber'] = aircraft_list

        # One request-owned snapshot supplies legacy currency contexts and the
        # Totals table. Never cache personal summaries across accounts/requests.
        all_totals = list(AllTotal.objects.filter(user=user))
        totals_by_category = {row.total: row for row in all_totals}
        for category in ('ASEL', 'AMEL', 'ASES', 'AMES', 'HELO', 'GYRO'):
            context[category.lower()+'_total'] = totals_by_category.get(category, 0)

        # Share the same instrument counts with the mobile API.
        instrument_snapshot = instrument_recency(user)
        context.update(instrument_snapshot)
        context['instrument_categories'] = instrument_recency_categories(user, initial=instrument_snapshot)

        from .pilot_time import pilot_time_report, report_context
        pilot_time = pilot_time_report(user)
        context.update(report_context(pilot_time))
        from home.training_programs import training_program_totals
        from .instrument_credit import instrument_airplane_device_credit
        context['instrument_device_credit'] = instrument_airplane_device_credit(user)
        context['simulator_program_totals'] = training_program_totals(user)


        context['aircraft_type_rating'] = Aircraft.objects.filter(user=user).filter(requires_type=True)
        from home.passenger_currency import passenger_currency
        passenger = passenger_currency(user)
        context['passenger_categories'] = passenger['categories']
        context['passenger_types'] = passenger['types']
        context['type_currency'] = {row['label']: (row['day']['count'], row['day']['current'], row['night']['count'], row['night']['current']) for row in passenger['types']}

        context['expiry_date'] = medical_expiry_date(user.profile)
        context['medical_alert'] = medical_expiration_alert(
            context['expiry_date'],
        )

        medical = dict(context['medical_alert'], medical=True) if context['medical_alert'] else None
        instrument_notices = [notice for snapshot in context['instrument_categories']
                              if (notice := instrument_currency_notice(user, snapshot))]
        context['dashboard_reminders'] = ordered_reminders(
            ([medical] if medical else []) + context['reminders'] + instrument_notices)

        from .reminders import web_reminder_token, web_reminder_hidden
        from django.utils import timezone
        visible_reminders = []
        from home.regulatory_preferences import annotate
        for notice in context['dashboard_reminders']:
            notice = annotate(user.profile, notice)
            if web_reminder_hidden(user.profile.web_reminder_preferences, notice, timezone.localdate()):
                continue
            if notice['severity'] in ('danger', 'warning'):
                notice['web_action_token'] = web_reminder_token(user, notice)
            visible_reminders.append(notice)
        from home.medical_reminders import medical_hidden
        context['medical_card_notice'] = {**context['medical_alert'], 'medical': True,
                                          'web_action_token': web_reminder_token(user, {**context['medical_alert'], 'medical': True})}
        context['medical_card_visible'] = context['medical_alert']['severity'] != 'success' and not medical_hidden(user.profile, context['medical_alert'])
        visible_reminders = [row for row in visible_reminders if not row.get('medical')]
        context['dashboard_reminders'] = visible_reminders
        context['reminder_groups'] = reminder_groups(context['dashboard_reminders'])
        for group in context['reminder_groups']:
            group['medical_rows'] = [row for row in group['rows'] if row.get('medical')]
            available = [row for row in group['rows'] if not row.get('medical')]
            group['preview_rows'] = available if group['key'] == 'milestones' else available[:3]
            preview_ids = {id(row) for row in group['preview_rows']}
            group['extra_rows'] = [row for row in available if id(row) not in preview_ids]


        context['new_user_aircraft'] = not Aircraft.objects.filter(user=user).exists()
        context['new_user_tailnumber'] = not TailNumber.objects.filter(user=user).exists()
        context['new_user_flight'] = not Flight.objects.filter(user=user).exists()
        context['show_previous_totals_prompt'] = context['new_user_flight'] and not Imported.objects.filter(user=user).exists()
        from .onboarding import setup_context
        context['setup'] = setup_context(user,
            has_aircraft=not context['new_user_aircraft'],
            has_tailnumber=not context['new_user_tailnumber'],
            has_flight=not context['new_user_flight'],
            show=self.request.GET.get('setup') == '1')

        context['flights'] = Flight.objects.filter(user=user)
        from .pilot_time import SUMMARY_LABELS
        context['totals'] = [row for row in all_totals if (row.total_time or 0) > 0 or (row.simulator or 0) > 0]
        for total in context['totals']:
            total.display_name = SUMMARY_LABELS.get(total.total, total.total)
            total.launch_counts = next((row for row in pilot_time['launches'] if row['code'] == total.total == 'GL'), None)
        aircraft_ids = {name.casefold(): pk for name, pk in Aircraft.objects.filter(
            user=user).values_list('aircraft_type', 'pk')}
        context['stats'] = [stat for stat in AircraftTotal.objects.filter(user=user)
                            if stat.aircraft_type.casefold() in aircraft_ids]
        for stat in context['stats']:
            stat.detail_aircraft_id = aircraft_ids.get(stat.aircraft_type.casefold())
        context['regs'] = Regs.objects.filter(user=user)
        context['weights'] = Weight.objects.filter(
            user=user).exclude(total__lte=.1)
        context['powers'] = Power.objects.filter(user=user)
        context['aircraft_attributes'] = AircraftAttributeTotal.objects.filter(
            user=user).exclude(attribute='Simple').exclude(total__lte=.1)
        context['title'] = 'D-> | Home'
        context['page_title'] = "Home"
        return context


class StatisticsView(LoginRequiredMixin, ProfileNotActiveMixin, TemplateView):
    template_name = 'home/statistics_cards.html'

    def get(self, request, *args, **kwargs):
        from .statistics import flight_statistics
        from django.http import HttpResponseBadRequest
        try:
            report = flight_statistics(request.user, request.GET.get('year'))
        except ValueError as error:
            return HttpResponseBadRequest(str(error))
        return render(request, self.template_name, {'report': report})
