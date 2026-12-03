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


@admin.register(AccountActivity)
class AccountActivityAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'deletion_status', 'last_seen_at', 'timezone_name', 'notice_sent_at', 'delete_after')
    search_fields = ('user__username', 'user__email')
    exclude = ('notice_email_digest',)

    def get_readonly_fields(self, request, obj=None):
        return super().get_readonly_fields(request, obj) + ('deletion_status',)

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser
