from django import forms
from django.contrib import messages
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseRedirect
from django.urls import reverse
from accounts.deletion import account_deletion_resources
from django.contrib import admin
from django.contrib.auth.models import User
from django.contrib.admin import AdminSite
from .models import *
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserCreationForm, UserChangeForm
from django.contrib.auth.models import User


admin.site.site_title = 'Direct2Logbook Admin'
admin.site.site_header = 'Direct2Logbook Admin'

class EmailRequiredMixin(object):
    def __init__(self, *args, **kwargs):
        super(EmailRequiredMixin, self).__init__(*args, **kwargs)
        # make user email field required
        self.fields['email'].required = True


class MyUserCreationForm(EmailRequiredMixin, UserCreationForm):
    pass


class MyUserChangeForm(EmailRequiredMixin, UserChangeForm):
    pass


class EmailRequiredUserAdmin(UserAdmin):
    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        return fields + ('support_access_link', 'account_deletion_status') if request.user.is_superuser and obj else fields

    def get_fieldsets(self, request, obj=None):
        fields = super().get_fieldsets(request, obj)
        if request.user.is_superuser and obj:
            fields = tuple(fields) + (('Support', {'fields': ('support_access_link', 'account_deletion_status')}),)
        return fields

    @admin.display(description='Account Deletion Status')
    def account_deletion_status(self, obj):
        from accounts.models import AccountActivity
        activity = AccountActivity.objects.filter(user=obj).first()
        if activity is None:
            return 'Not Scheduled'
        from django.utils.html import format_html
        label = f'Held · {activity.deletion_status}' if activity.hold_deletion else activity.deletion_status
        return format_html('{} · <a href="{}">Deletion Controls</a>', label,
            reverse('admin:accounts_accountactivity_change', args=[activity.pk]))

    @admin.display(description='Read-Only Support Access')
    def support_access_link(self, obj):
        if obj.is_superuser or not obj.is_active:
            return 'Unavailable for superusers or inactive accounts.'
        from django.utils.html import format_html
        return format_html('<a href="{}">View as This User (Read Only)</a>',
            reverse('support_access_start', args=[obj.pk]))

    form = MyUserChangeForm
    add_form = MyUserCreationForm
    add_fieldsets = ((None, {
        'fields': ('username', 'email', 'password1', 'password2'),
        'classes': ('wide',)
    }),)

    def get_deleted_objects(self, objs, request):
        deleted, counts, permissions, protected = super().get_deleted_objects(objs, request)
        # Account deletion is a separate authorized cascade with its own billing
        # and external-resource checks; read-only views block individual deletion.
        from operations.admin_utils import ReadOnlyRecordAdmin
        from accounts.models import AccountActivity
        if self.has_delete_permission(request):
            permissions.difference_update(
                model._meta.verbose_name for model, model_admin in self.admin_site._registry.items()
                if isinstance(model_admin, ReadOnlyRecordAdmin) or model is AccountActivity
            )
        for user in objs:
            try:
                resources = account_deletion_resources(user, user._state.db or 'default')
                user._external_cleanup_required = any(resources)
            except ProtectedError as error:
                protected.append(str(error.args[0]))
        return deleted, counts, permissions, protected

    def delete_model(self, request, obj):
        pending = getattr(obj, '_external_cleanup_required', False)
        super().delete_model(request, obj)
        if pending:
            self.message_user(request, 'Stripe/file cleanup is queued after commit. Check Account deletion cleanups until it completes.', messages.WARNING)

    def delete_queryset(self, request, queryset):
        pending = any(getattr(user, '_external_cleanup_required', False) for user in queryset)
        super().delete_queryset(request, queryset)
        if pending:
            self.message_user(request, 'Stripe/file cleanup is queued after commit. Check Account deletion cleanups until it completes.', messages.WARNING)

    def delete_view(self, request, object_id, extra_context=None):
        try:
            return super().delete_view(request, object_id, extra_context)
        except ProtectedError as error:
            # A billing task may claim the account after the confirmation page loads.
            self.message_user(request, str(error.args[0]), messages.ERROR)
            return HttpResponseRedirect(reverse('admin:auth_user_change', args=[object_id]))

    def changelist_view(self, request, extra_context=None):
        try:
            return super().changelist_view(request, extra_context)
        except ProtectedError as error:
            self.message_user(request, str(error.args[0]), messages.ERROR)
            return HttpResponseRedirect(reverse('admin:auth_user_changelist'))


admin.site.unregister(User)
admin.site.register(User, EmailRequiredUserAdmin)


class ApproachInline(admin.TabularInline):
    model = Approach

class HoldingInline(admin.TabularInline):
    model = Holding

class FlightAdmin(admin.ModelAdmin):
    readonly_fields = ('logbook_number',)

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and not (obj and obj.has_signed_lesson)

    inlines = [
        ApproachInline,
        HoldingInline,
    ]

    list_display = ('logbook_number', 'pk', 'user', 'date', 'route', 'aircraft_type', 'registration', 'duration',
    'landings_day', 'landings_night', 'night', 'instrument',
    'cross_country', 'second_in_command', 'pilot_in_command', 'simulated_instrument',
    'instructor', 'dual', 'simulator', 'solo', 'remarks', 'route_data', 'map_error',
     'duplicate_error')
    empty_value_display = ''

    list_filter = ('user',)
    search_fields = ['route',]

class AircraftClassificationAdminForm(forms.ModelForm):
    class Meta:
        model = Aircraft
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['simple'].disabled = True
        self.fields['simple'].widget = forms.HiddenInput()
        if not self.instance._state.adding and not self.instance.aircraft_category:
            self.fields['aircraft_category'].required = False

    def clean(self):
        from flights.record_validation import validate_aircraft
        from flights.aircraft_characteristics import normalize_characteristics
        cleaned = normalize_characteristics(super().clean(), self.instance)
        self.cleaned_data = cleaned
        for field, message in validate_aircraft(cleaned, self.instance, user=cleaned.get('user')).items():
            self.add_error(field if field in self.fields else None, message)
        return cleaned


class AircraftAdmin(admin.ModelAdmin):
    form = AircraftClassificationAdminForm
    list_display = ('aircraft_type', 'user', 'pk', 'turbine', 'piston', 'requires_type',
    'tailwheel', 'compleks', 'high_performance', 'aircraft_category', 'aircraft_class', 'image')

    list_filter = ('user',)

class TailnumberAdminForm(forms.ModelForm):
    class Meta:
        model = TailNumber
        exclude = ['is_91', 'is_121', 'is_125', 'is_135', 'is_137']

    def clean(self):
        from flights.record_validation import validate_tailnumber
        cleaned = super().clean()
        for field, message in validate_tailnumber(cleaned, self.instance, user=cleaned.get('user')).items():
            self.add_error(field if field in self.fields else None, message)
        return cleaned


class TailnumberAdmin(admin.ModelAdmin):
    form = TailnumberAdminForm

    def get_changelist_form(self, request, **kwargs):
        return super().get_changelist_form(request, **{'form': self.form, **kwargs})

    list_display = ('registration', 'user', 'pk', 'aircraft')
    list_display_links = ('pk',)
    list_editable = ('registration',)
    search_fields = ('registration',)
    empty_value_display = ''

    list_filter = ('user',)

class MapDataAdmin(admin.ModelAdmin):
    list_display = ('icao', 'iata', 'faa_codes', 'name', 'city', 'state', 'country', 'airport_type', 'has_control_tower', 'ourairports_id')
    search_fields = ('city', 'state', 'country', 'iata', 'icao', 'identifiers')
    empty_value_display = ''
    readonly_fields = ('identifier_summary', 'has_control_tower', 'control_tower_source',
                       'control_tower_effective_date', 'control_tower_source_modified_at', 'control_tower_checked_at')
    list_filter = ('has_control_tower',)

    @admin.display(description='FAA')
    def faa_codes(self, obj):
        return ', '.join(obj.identifiers.get('faa', []))

    @admin.display(description='All Airport Identifiers')
    def identifier_summary(self, obj):
        return ' | '.join(f"{kind.upper()}: {', '.join(codes)}"
                          for kind, codes in sorted(obj.identifiers.items())) or '—'

class AllTotalAdmin(admin.ModelAdmin):
    readonly_fields = ('rolling_as_of',)
    list_display = ('user', 'pk', 'total', 'total_time', 'pilot_in_command', 'second_in_command', 'cross_country', 'instructor', 'dual', 'solo', 'instrument', 'night', 'simulated_instrument', 'simulator', 'landings_day', 'landings_night', 'landings_total')
    empty_value_display = ''

    list_filter = ('user',)

class AircraftTotalAdmin(admin.ModelAdmin):
    readonly_fields = ('rolling_as_of',)
    list_display = ('user', 'pk', 'aircraft_type', 'total_time')
    empty_value_display = ''

    list_filter = ('user',)

class ApproachAdmin(admin.ModelAdmin):
    list_display = ('flight_object', 'approach_type', 'number')


class HoldingAdmin(admin.ModelAdmin):
    list_display = ('flight_object', 'hold')


class RegAdmin(admin.ModelAdmin):
    list_display = ('user', 'reg_type', 'pilot_in_command', 'second_in_command')

    list_filter = ('user',)

class WeightAdmin(admin.ModelAdmin):
    list_display = ('user', 'weight', 'total')

    list_filter = ('user',)

class PowerAdmin(admin.ModelAdmin):
    list_display = ('user', 'role', 'turbine', 'piston')

    list_filter = ('user',)

# admin.site.unregister(User)
# admin.site.register(User, UserAdmin)
admin.site.register(Flight, FlightAdmin)
admin.site.register(Aircraft, AircraftAdmin)

admin.site.register(Holding, HoldingAdmin)
admin.site.register(Approach, ApproachAdmin)

admin.site.register(TailNumber, TailnumberAdmin)

admin.site.register(Imported)
admin.site.register(AllTotal, AllTotalAdmin)
admin.site.register(AircraftTotal, AircraftTotalAdmin)
admin.site.register(Power, PowerAdmin)
admin.site.register(Regs, RegAdmin)
admin.site.register(AircraftAttributeTotal)
admin.site.register(Weight, WeightAdmin)
admin.site.register(MapData, MapDataAdmin)


from operations.admin_utils import ReadOnlyRecordAdmin

@admin.register(LogbookSequence)
class LogbookSequenceAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'last_flight_number', 'last_lesson_number')
