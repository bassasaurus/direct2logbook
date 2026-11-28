from django.contrib import admin
from django.utils.html import format_html
from .models import Signature


@admin.register(Signature)
class SignatureAdmin(admin.ModelAdmin):
    list_display = ('user', 'signature_preview')

    def signature_preview(self, obj):
        if obj.rendered_signature:
            return format_html(
                '<img src="{}" height="80" style="border:1px solid #ccc"/>',
                obj.rendered_signature
            )
        return "No signature"

    signature_preview.short_description = "Signature"

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import Endorsement, EndorsementInvalidation, EndorsementDelivery, InstructorEmailChallenge, EndorsementInvitation


@admin.register(Endorsement)
class EndorsementAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'kind', 'completed_date', 'flight_index', 'created_at')
    list_filter = ('kind', 'completed_date')
    search_fields = ('user__username', 'user__email', 'fingerprint')

    def get_readonly_fields(self, request, obj=None):
        return (*super().get_readonly_fields(request, obj), 'signed_text')

    @admin.display(description='Signed Endorsement')
    def signed_text(self, obj):
        return obj.signed_data['body']


@admin.register(EndorsementInvalidation)
class EndorsementInvalidationAdmin(ReadOnlyRecordAdmin):
    list_display = ('endorsement', 'actor_id', 'created_at')


@admin.register(EndorsementDelivery)
class EndorsementDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('endorsement', 'recipient', 'sent_at', 'attempts', 'failed')


@admin.register(InstructorEmailChallenge)
class InstructorEmailChallengeAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'created_at', 'expires_at', 'consumed_at')


@admin.register(EndorsementInvitation)
class EndorsementInvitationAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'created_at', 'expires_at', 'consumed_at', 'revoked_at')
