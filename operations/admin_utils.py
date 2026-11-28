"""Inspection-only admin views for records controlled by application workflows."""
from django.contrib import admin


class ReadOnlyRecordAdmin(admin.ModelAdmin):
    actions = None
    exclude = ('encrypted_data', 'token_digest', 'code_hash')
    list_per_page = 50

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields
                     if field.name not in self.exclude)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
