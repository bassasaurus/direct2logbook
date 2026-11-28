from django.contrib import admin


from operations.admin_utils import ReadOnlyRecordAdmin
from .models import PDFRequest


@admin.register(PDFRequest)
class PDFRequestAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'status', 'render_attempts', 'created_at')
