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
