from django.contrib import admin

# Register your models here.

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import CSVImportBatch


@admin.register(CSVImportBatch)
class CSVImportBatchAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'status', 'row_count', 'created_at')
