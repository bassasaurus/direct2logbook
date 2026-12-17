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
from .models import AndroidUpdatePushDelivery


@admin.register(AndroidUpdatePushDelivery)
class AndroidUpdatePushDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('publication', 'session', 'build', 'status', 'attempts', 'error_code', 'next_attempt')
    list_filter = ('status',)
    list_select_related = ('publication', 'session')

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)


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


from .models import AndroidBetaTester, AndroidBetaPublication, AndroidBetaDelivery


class SuperuserBetaAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission
    has_delete_permission = has_view_permission


@admin.register(AndroidBetaTester)
class AndroidBetaTesterAdmin(SuperuserBetaAdmin):
    list_display = ('email', 'track', 'active')
    list_filter = ('track', 'active')
    search_fields = ('email',)


@admin.register(AndroidBetaPublication)
class AndroidBetaPublicationAdmin(SuperuserBetaAdmin):
    list_display = ('version', 'build', 'track', 'published_at')
    list_filter = ('track',)
    actions = ('confirm_published',)

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.published_at:
            return ('track', 'version', 'build', 'download_url', 'published_at', 'created_at')
        return ('published_at', 'created_at')

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description='Confirm Published in Google Play and Email Testers')
    def confirm_published(self, request, queryset):
        from .beta_emails import confirm_publication
        count = sum(confirm_publication(pk) for pk in queryset.values_list('pk', flat=True))
        self.message_user(request, f'{count} tester email(s) queued. Use only after Play confirms this release is available on its track.')


@admin.register(AndroidBetaDelivery)
class AndroidBetaDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('publication', 'recipient', 'status', 'attempts', 'sent_at', 'error_code')
    list_filter = ('status', 'publication__track')
    list_select_related = ('publication',)
    actions = ('retry_unsent',)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_retry_permission(self, request):
        return self.has_module_permission(request)

    @admin.action(description='Retry Pending or Failed Emails', permissions=['retry'])
    def retry_unsent(self, request, queryset):
        from .beta_emails import queue_deliveries
        ids = list(queryset.filter(status__in=['pending', 'failed']).values_list('pk', flat=True))
        queue_deliveries(ids)
        self.message_user(request, f'{len(ids)} email(s) queued. Sent, Sending, and Delivery Uncertain records were not resent.')


from .models import MobileSocialChallenge


@admin.register(MobileSocialChallenge)
class MobileSocialChallengeAdmin(ReadOnlyRecordAdmin):
    exclude = ('nonce_digest',)
    list_display = ('id', 'provider', 'created_at', 'expires_at', 'used_at')
