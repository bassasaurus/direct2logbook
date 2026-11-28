from django.contrib import admin

# Register your models here.

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import MobileSyncReceipt


@admin.register(MobileSyncReceipt)
class MobileSyncReceiptAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'operation_id', 'created_at')
