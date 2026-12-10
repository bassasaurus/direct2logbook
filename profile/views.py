from django.urls import reverse_lazy
from django.shortcuts import get_object_or_404, redirect, reverse
from django.core.exceptions import ObjectDoesNotExist
from django.contrib.auth.mixins import UserPassesTestMixin
from django.views.generic import TemplateView, UpdateView
from .models import Profile
from .access import has_logbook_access
from .billing import cancellation_scheduled, billing_period_expired
from .forms import MedicalForm, ProfileForm, CertificatesForm
import uuid
from django.core import signing
from payments.checkout import SALT
from accounts.views import LoginRequiredMixin
from logbook import settings
from django.views import View
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
import base64


class ProfileNotActiveMixin(UserPassesTestMixin, View):

    def test_func(self):

        user = self.request.user
        profile = Profile.objects.get(user=user)

        if has_logbook_access(profile):
            return True
        from accounts.early_access import early_access_status
        # Ended alpha/beta users retain read-only access to their own records.
        return self.request.method in ('GET', 'HEAD', 'OPTIONS') and early_access_status(user.pk) is not None

    def handle_no_permission(self):

        return redirect(reverse('profile'))


class OwnObjectUserMixin(UserPassesTestMixin):

    def test_func(self):
        object = self.get_object()
        if self.request.user.pk == object.pk:
            return True
        else:
            return False

    def handle_no_permission(self):

        return redirect(reverse('profile'))


class OwnObjectProfileMixin(UserPassesTestMixin):

    def test_func(self):
        object = self.get_object()
        if self.request.user.pk == object.user.pk:
            return True
        else:
            return False

    def handle_no_permission(self):

        return redirect(reverse('profile'))


class ProfileView(LoginRequiredMixin, TemplateView):
    model = Profile
    template_name = 'profile/profile.html'

    def post(self, request, *args, **kwargs):
        if request.POST.get('section') == 'defaults':
            return SettingsView.as_view()(request, *args, **kwargs)
        profile = get_object_or_404(Profile, user=request.user)
        form = CertificatesForm(request.POST, instance=profile)
        if form.is_valid():
            # Ownership comes from the session; ignore submitted user/profile IDs.
            for field in form.fields:
                setattr(profile, field, form.cleaned_data[field])
            profile.save(update_fields=list(form.fields))
            return redirect('profile')
        return self.render_to_response(self.get_context_data(certificates_form=form), status=400)

    def get_context_data(self, **kwargs):
        context = super(ProfileView, self).get_context_data(**kwargs)
        user = self.request.user
        profile = Profile.objects.get(user=user)

        billing_ready = bool(
            profile.customer_id and profile.subscription_id and profile.end_date
        )
        from accounts.early_access import early_access_status
        context['early_access'] = early_access_status(user.pk)
        context['billing_pending'] = not billing_ready and not context['early_access']
        context['passed_end_date'] = billing_period_expired(profile)
        context['cancellation_scheduled'] = cancellation_scheduled(profile)

        context['checkout_request'] = '' if getattr(user, 'is_impersonate', False) else signing.dumps(
            {'user': user.pk, 'nonce': uuid.uuid4().hex}, salt=SALT)

        signature = profile if profile.encrypted_signature else None

        context['signature'] = signature
        context['profile'] = profile
        context.setdefault('certificates_form', CertificatesForm(instance=profile))
        context['customer_id'] = profile.customer_id
        context['user_email'] = str(user.email)
        context['title'] = "D-> | Profile"
        context['parent_name'] = 'Home'
        context['parent_link'] = reverse('home')
        context['page_title'] = 'Profile'

        return context


@method_decorator(never_cache, name='dispatch')
class BillingStatusView(LoginRequiredMixin, View):
    def get(self, request):
        profile = Profile.objects.get(user=request.user)
        from accounts.early_access import early_access_status
        early = early_access_status(request.user.pk)
        ready = bool(early) or profile.free_access or bool(
            profile.customer_id and profile.subscription_id and profile.end_date
        )
        return JsonResponse({'ready': ready})


class ProfileUpdateView(LoginRequiredMixin, OwnObjectProfileMixin, UpdateView):

    def get_context_data(self, **kwargs):
        context = super(ProfileUpdateView, self).get_context_data(**kwargs)

        context['title'] = "D-> | Update Company"
        context['parent_name'] = 'Profile'
        context['parent_link'] = reverse('profile')
        context['page_title'] = 'Update Company'
        context['home_link'] = reverse('home')
        return context

    model = Profile
    form_class = ProfileForm
    template_name = 'profile/profile_update.html'
    success_url = reverse_lazy('profile')


class MedicalUpdateView(LoginRequiredMixin, UpdateView):
    form_class = MedicalForm
    template_name = 'home/medical_update.html'
    success_url = reverse_lazy('manage_reminders')

    def get_object(self, queryset=None):
        return get_object_or_404(Profile, user=self.request.user)

    def form_valid(self, form):
        from home.medical_reminders import clear_medical_preferences
        response = super().form_valid(form)
        clear_medical_preferences(self.object)
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(title='D-> | Update Medical', page_title='Update Medical',
                       parent_name='Reminders', parent_link=reverse('manage_reminders'))
        return context


def flight_defaults_form(user, data=None):
    from flights.models import Aircraft
    from .forms import DefaultsForm
    profile = Profile.objects.get(user=user)
    aircraft = Aircraft.objects.filter(user=user, is_default=True).first()
    return profile, DefaultsForm(data, user=user, initial={
        'operating_rule': profile.default_operating_rule, 'aircraft': aircraft,
        'default_pic': bool(aircraft and aircraft.default_crew_role == 'PIC'),
        'default_sic': bool(aircraft and aircraft.default_crew_role == 'SIC'),
        'default_cross_country': bool(aircraft and aircraft.default_cross_country)})


def save_flight_defaults(request):
    from django.db import transaction
    from django.contrib.auth import get_user_model
    from flights.models import Aircraft
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        profile, form = flight_defaults_form(request.user, request.POST)
        if form.is_valid():
            profile.default_operating_rule = form.cleaned_data['operating_rule']
            profile.setup_defaults_status = 'saved'
            profile.save(update_fields=['default_operating_rule', 'setup_defaults_status'])
            Aircraft.objects.filter(user=request.user, is_default=True).update(is_default=False)
            aircraft = form.cleaned_data['aircraft']
            if aircraft:
                Aircraft.objects.filter(user=request.user, pk=aircraft.pk).update(is_default=True,
                    default_crew_role='PIC' if form.cleaned_data['default_pic'] else 'SIC' if form.cleaned_data['default_sic'] else '',
                    default_cross_country=form.cleaned_data['default_cross_country'])
    return form


class SettingsView(LoginRequiredMixin, TemplateView):
    template_name = 'profile/settings.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['setup_defaults'] = self.request.GET.get('setup') == '1'
        if 'defaults_form' not in context:
            _, context['defaults_form'] = flight_defaults_form(self.request.user)
        from .forms import CfiFeaturesForm
        context.setdefault('cfi_features_form', CfiFeaturesForm(instance=Profile.objects.get(user=self.request.user)))
        from .forms import PilotCertificateForm
        context.setdefault('pilot_certificate_form', PilotCertificateForm(instance=self.request.user.profile))
        context.update(title='D-> | Settings', page_title='Settings',
                       parent_name='Home', parent_link=reverse('home'))
        return context

    def post(self, request, *args, **kwargs):
        if request.POST.get('section') == 'pilot_certificate':
            from .forms import PilotCertificateForm
            form = PilotCertificateForm(request.POST, instance=request.user.profile)
            if form.is_valid():
                form.save()
                return redirect('settings')
            return self.render_to_response(self.get_context_data(pilot_certificate_form=form), status=400)
        if request.POST.get('section') == 'cfi_features':
            from .forms import CfiFeaturesForm
            form = CfiFeaturesForm(request.POST, instance=request.user.profile)
            if form.is_valid():
                form.save()
                return redirect('settings')
            return self.render_to_response(self.get_context_data(cfi_features_form=form), status=400)
        form = save_flight_defaults(request)
        if form.is_valid():
            if request.GET.get('setup') == '1':
                return redirect(reverse('home') + '#setup-checklist')
            return redirect('settings')
        return self.render_to_response(self.get_context_data(defaults_form=form), status=400)
