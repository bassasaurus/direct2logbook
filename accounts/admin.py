from django.contrib import admin
from django.utils import timezone

from .deletion import publish_cleanup
from .models import AccountDeletionCleanup


@admin.register(AccountDeletionCleanup)
class AccountDeletionCleanupAdmin(admin.ModelAdmin):
    list_display = ('id', 'created_at', 'attempts', 'next_attempt_at', 'last_error')
    readonly_fields = ('id', 'customer_ids', 'subscription_ids', 'media_names',
                       'attempts', 'last_error', 'next_attempt_at', 'created_at')
    actions = ['retry_cleanup']

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description='Retry selected account cleanups')
    def retry_cleanup(self, request, queryset):
        queryset.update(next_attempt_at=timezone.now())
        for cleanup_id in queryset.values_list('pk', flat=True):
            publish_cleanup(str(cleanup_id))
        self.message_user(
            request, 'Cleanup retries requested. Pending records remain until cleanup succeeds.')


from operations.admin_utils import ReadOnlyRecordAdmin
from .models import SupportAccessSession


@admin.register(SupportAccessSession)
class SupportAccessSessionAdmin(ReadOnlyRecordAdmin):
    list_display = ('administrator', 'target', 'reason', 'started_at', 'expires_at', 'ended_at', 'end_reason')
    list_filter = ('end_reason',)
    search_fields = ('administrator__username', 'target__username', 'reason')
    exclude = ('session_digest',)

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser


from .models import AccountActivity


class SuperuserDeletionControlsAdmin(admin.ModelAdmin):
    actions = None

    def has_module_permission(self, request):
        return bool(request and request.user.is_active and request.user.is_superuser)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AccountActivity)
class AccountActivityAdmin(SuperuserDeletionControlsAdmin):
    list_display = ('user', 'hold_deletion', 'deletion_status', 'last_seen_at', 'timezone_name', 'notice_sent_at', 'delete_after')
    list_filter = ('hold_deletion',)
    search_fields = ('user__username', 'user__email')
    exclude = ('notice_email_digest',)

    def has_add_permission(self, request):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields
                     if field.name not in (*self.exclude, 'hold_deletion', 'deletion_hold_reason')) + ('deletion_status',)

    def save_model(self, request, obj, form, change):
        from django.contrib.auth import get_user_model
        from django.core.exceptions import PermissionDenied
        from django.db import transaction
        if not self.has_change_permission(request, obj):
            raise PermissionDenied
        database = obj._state.db or 'default'
        with transaction.atomic(using=database):
            if not get_user_model().objects.using(database).select_for_update().filter(pk=obj.user_id).exists():
                raise PermissionDenied('This account no longer exists.')
            # Update only administrator-owned controls, never stale activity or
            # notice fields. The user lock serializes this with cleanup.
            if not AccountActivity.objects.using(database).filter(pk=obj.pk).update(
                hold_deletion=obj.hold_deletion, deletion_hold_reason=obj.deletion_hold_reason,
            ):
                raise PermissionDenied('This activity record no longer exists.')


from .models import AccountDeletionPolicy


@admin.register(AccountDeletionPolicy)
class AccountDeletionPolicyAdmin(SuperuserDeletionControlsAdmin):
    list_display = ('__str__', 'pause_automatic_deletions')
    fields = ('pause_automatic_deletions',)

    def changelist_view(self, request, extra_context=None):
        from django.core.exceptions import PermissionDenied
        from django.shortcuts import redirect
        from django.urls import reverse
        if not self.has_view_permission(request):
            raise PermissionDenied
        if AccountDeletionPolicy.objects.filter(pk=1).exists():
            return redirect(reverse('admin:accounts_accountdeletionpolicy_change', args=[1]))
        return redirect(reverse('admin:accounts_accountdeletionpolicy_add'))

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        context = dict(extra_context or {})
        context.update(title='Automatic Account Deletion Controls', subtitle=None)
        return super().changeform_view(request, object_id, form_url, context)

    def has_add_permission(self, request):
        return self.has_module_permission(request) and not AccountDeletionPolicy.objects.exists()

    def save_model(self, request, obj, form, change):
        from django.core.exceptions import PermissionDenied
        if not self.has_change_permission(request, obj):
            raise PermissionDenied
        obj.pk = 1
        super().save_model(request, obj, form, change)


from .models import ReleasePhase, EarlyAccessEnrollment


@admin.register(ReleasePhase)
class ReleasePhaseAdmin(SuperuserDeletionControlsAdmin):
    list_display = ('phase', 'public_started_at')
    readonly_fields = ('public_started_at',)
    actions = ('retry_launch_notices',)

    def has_add_permission(self, request):
        return self.has_module_permission(request) and not ReleasePhase.objects.exists()

    @admin.action(description='Retry Public Launch Notices')
    def retry_launch_notices(self, request, queryset):
        if not self.has_change_permission(request):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        from .early_access import queue_launch_notices
        queue_launch_notices()
        self.message_user(request, 'Launch notices queued. Already-sent notices are skipped.')


@admin.register(EarlyAccessEnrollment)
class EarlyAccessEnrollmentAdmin(SuperuserDeletionControlsAdmin):
    list_display = ('user', 'phase', 'enrolled_at', 'launch_notice_sent_at')
    list_filter = ('phase',)
    search_fields = ('user__email', 'user__username')
    readonly_fields = ('user', 'phase', 'enrolled_at', 'launch_notice_sent_at')

    def has_add_permission(self, request):
        return False
