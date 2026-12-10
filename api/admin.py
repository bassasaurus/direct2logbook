from django.contrib import admin

# Register your models here.

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import MobileSyncReceipt, LoginAttemptWindow


@admin.register(MobileSyncReceipt)
class MobileSyncReceiptAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'operation_id', 'created_at', 'response_retained')

    @admin.display(boolean=True, description='Response Retained')
    def response_retained(self, obj):
        return obj.response is not None


@admin.register(LoginAttemptWindow)
class LoginAttemptWindowAdmin(ReadOnlyRecordAdmin):
    list_display = ('key', 'started_at', 'attempts')


class DeviceSessionStateFilter(admin.SimpleListFilter):
    title = 'session status'
    parameter_name = 'session_status'

    def lookups(self, request, model_admin):
        return [('valid', 'Unexpired / Not Revoked'), ('revoked', 'Revoked'), ('expired', 'Expired')]

    def queryset(self, request, queryset):
        from django.utils import timezone
        if self.value() == 'valid':
            return queryset.filter(revoked_at__isnull=True, expires_at__gt=timezone.now())
        if self.value() == 'revoked':
            return queryset.filter(revoked_at__isnull=False)
        if self.value() == 'expired':
            return queryset.filter(revoked_at__isnull=True, expires_at__lte=timezone.now())
        return queryset


from .models import DeviceSession
from .models import MobilePushDevice, TrainingPushEvent, TrainingPushDelivery


@admin.register(MobilePushDevice)
class MobilePushDeviceAdmin(ReadOnlyRecordAdmin):
    list_display = ('session', 'updated_at')
    list_select_related = ('session',)


@admin.register(TrainingPushEvent)
class TrainingPushEventAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'event', 'created_at')
    list_filter = ('event',)
    list_select_related = ('user',)


@admin.register(TrainingPushDelivery)
class TrainingPushDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'event', 'session', 'status', 'attempts', 'error_code', 'next_attempt', 'updated_at')
    list_filter = ('status', 'error_code')
    list_select_related = ('event', 'session')


@admin.register(DeviceSession)
class DeviceSessionAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'session_status', 'device_model', 'platform', 'os_version', 'app_version',
                    'created_at', 'last_seen_at', 'expires_at', 'revoked_at')
    list_filter = (DeviceSessionStateFilter, 'platform', 'device_model', 'app_version', 'os_version')
    search_fields = ('user__username', 'user__email', 'device_model')
    list_select_related = ('user',)
    exclude = ('token_digest', 'auth_hash')
    actions = ('revoke_sessions',)

    @admin.display(description='Status')
    def session_status(self, obj):
        from django.utils import timezone
        from django.utils.crypto import constant_time_compare
        if obj.revoked_at:
            return 'Revoked'
        if obj.expires_at <= timezone.now():
            return 'Expired'
        if not obj.user.is_active:
            return 'Account Disabled'
        if not constant_time_compare(obj.auth_hash, obj.user.get_session_auth_hash()):
            return 'Credentials Changed'
        return 'Signed In'

    def has_revoke_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    @admin.action(description='Revoke selected device sessions', permissions=['revoke'])
    def revoke_sessions(self, request, queryset):
        from django.utils import timezone
        count = queryset.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        self.message_user(request, f'{count} device session(s) revoked.')


from .models import MobileRelease


@admin.register(MobileRelease)
class MobileReleaseAdmin(admin.ModelAdmin):
    list_display = ('channel', 'version', 'build', 'available', 'updated_at')
    readonly_fields = ('updated_at',)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission
    has_delete_permission = has_view_permission
