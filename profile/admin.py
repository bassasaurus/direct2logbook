from django.contrib import admin
from .models import Profile


class ProfileAdmin(admin.ModelAdmin):
    readonly_fields = ('signature_preview', 'encrypted_signature')

    def get_fieldsets(self, request, obj=None):
        fields = tuple(field.name for field in self.model._meta.fields
                       if field.editable and not field.primary_key and field.name != 'user')
        return ((None, {'fields':('user',)}),
                ('Signature', {'fields':('signature_preview','encrypted_signature')}),
                ('Profile', {'fields':fields}))

    @admin.display(description='Current Signature')
    def signature_preview(self, obj):
        from django.utils.html import format_html
        from django.core.exceptions import ImproperlyConfigured
        from endorsement.encryption import SignatureDecryptionError
        try:
            image = obj.rendered_signature
        except (ImproperlyConfigured, SignatureDecryptionError):
            return 'Signature cannot be decrypted with the configured key.'
        return format_html('<img src="{}" height="80" alt="Signature">', image) if image else 'No signature'

    list_display = (
        'user',
        'pk',
        'customer_id',
        'subscription_id',
        'trial',
        'trial_expiring',
        'active',
        'monthly',
        'yearly',
        'end_date',
        'canceled',
        'expired',
        'company',
        'has_signature',
    )
    @admin.display(boolean=True, description='Signature')
    def has_signature(self, obj):
        return bool(obj.encrypted_signature)

    empty_value_display = ''


admin.site.register(Profile, ProfileAdmin)

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import Reminder


@admin.register(Reminder)
class ReminderAdmin(ReadOnlyRecordAdmin):
    list_display = ('__str__', 'user', 'kind')
