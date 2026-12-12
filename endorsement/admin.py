from django.contrib import admin
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from operations.admin_utils import ReadOnlyRecordAdmin
from .models import EndorsementInvitationDelivery, EndorsementLifecycle, EndorsementRescissionChallenge, EndorsementCorrectionRequest, EndorsementInvalidationDelivery, Endorsement, EndorsementInvalidation, EndorsementDelivery, InstructorEmailChallenge, EndorsementInvitation, EndorsementTestingSettings


class TestingTrainingDeletionAdmin(ReadOnlyRecordAdmin):
    def has_delete_permission(self, request, obj=None):
        user = getattr(request, 'user', None)
        return bool(user and user.is_active and user.is_staff and user.is_superuser
                    and EndorsementTestingSettings.objects.filter(pk=1, allow_endorsement_deletion=True).exists())

    def get_actions(self, request):
        if not self.has_delete_permission(request):
            return {}
        action = self.get_action('delete_selected')
        return {'delete_selected': action} if action else {}

    def get_deleted_objects(self, objs, request):
        deleted, counts, permissions, protected = super().get_deleted_objects(objs, request)
        if self.has_delete_permission(request):
            from api.models import TrainingPushEvent, TrainingPushDelivery
            from .models import GroundTrainingRecord
            # Delete the endorsement's dependent test records in the same
            # confirmed operation; their individual Admin views stay read-only.
            permissions.difference_update(model._meta.verbose_name for model in
                                          (EndorsementInvitationDelivery, GroundTrainingRecord, TrainingPushEvent, TrainingPushDelivery, TrainingNotification, EndorsementDelivery, EndorsementInvalidation, EndorsementInvalidationDelivery, EndorsementCorrectionRequest, EndorsementLifecycle, EndorsementRescissionChallenge, InstructorTestResult, InstructorTestResultEvent))
        return deleted, counts, permissions, protected


@admin.register(Endorsement)
class EndorsementAdmin(TestingTrainingDeletionAdmin):
    list_display = ('id', 'lesson_number', 'flight_number', 'user', 'student_user', 'instructor_user', 'kind', 'completed_date', 'issuing_instructor', 'flight_index', 'created_at')
    list_filter = ('kind', 'completed_date', 'issuing_instructor')
    search_fields = ('user__username', 'user__email', 'student_user__email', 'instructor_user__email', 'fingerprint')

    def delete_model(self, request, obj):
        from .signing_service import reset_corrected_reminder
        with transaction.atomic():
            obj.delete()
            if obj.user_id: reset_corrected_reminder(obj.user, obj)

    def delete_queryset(self, request, queryset):
        from .signing_service import reset_corrected_reminder
        with transaction.atomic():
            records = list(queryset.select_related('user'))
            queryset.delete()
            for obj in records:
                if obj.user_id: reset_corrected_reminder(obj.user, obj)

    def get_readonly_fields(self, request, obj=None):
        return (*super().get_readonly_fields(request, obj), 'signed_text')

    @admin.display(description='Signed Endorsement')
    def signed_text(self, obj):
        return obj.signed_data['body']


@admin.register(EndorsementInvalidation)
class EndorsementInvalidationAdmin(ReadOnlyRecordAdmin):
    list_display = ('endorsement', 'source', 'actor_id', 'created_at')


@admin.register(EndorsementDelivery)
class EndorsementDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('endorsement', 'recipient', 'sent_at', 'attempts', 'failed')


@admin.register(InstructorEmailChallenge)
class InstructorEmailChallengeAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'user', 'created_at', 'expires_at', 'consumed_at')


@admin.register(EndorsementInvitation)
class EndorsementInvitationAdmin(TestingTrainingDeletionAdmin):
    list_display = ('id', 'user', 'created_at', 'expires_at', 'consumed_at', 'revoked_at')


@admin.register(EndorsementTestingSettings)
class EndorsementTestingSettingsAdmin(admin.ModelAdmin):
    fields = ('allow_endorsement_deletion', 'updated_at', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')
    actions = None

    def has_module_permission(self, request):
        user = request.user
        return user.is_active and user.is_staff and user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        obj, _ = EndorsementTestingSettings.objects.get_or_create(pk=1)
        return redirect(reverse('admin:signature_endorsementtestingsettings_change', args=[obj.pk]))

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(EndorsementInvalidationDelivery)
class EndorsementInvalidationDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('invalidation', 'recipient', 'sent_at', 'attempts', 'failed')


@admin.register(EndorsementCorrectionRequest)
class EndorsementCorrectionRequestAdmin(ReadOnlyRecordAdmin):
    list_display = ('id','user','endorsement','invitation','created_at','resolved_at','notified_at')


@admin.register(EndorsementRescissionChallenge)
class EndorsementRescissionChallengeAdmin(ReadOnlyRecordAdmin):
    list_display=('endorsement','created_at','expires_at','consumed_at')


@admin.register(EndorsementLifecycle)
class EndorsementLifecycleAdmin(ReadOnlyRecordAdmin):
    list_display=('endorsement','expires_on','signing_timezone','expires_at','notified_at','attempts')


from .models import InstructorTestResult, InstructorTestResultEvent


@admin.register(InstructorTestResult)
class InstructorTestResultAdmin(ReadOnlyRecordAdmin):
    list_display = ('endorsement', 'outcome', 'test_date', 'updated_at')
    list_filter = ('outcome',)


@admin.register(InstructorTestResultEvent)
class InstructorTestResultEventAdmin(ReadOnlyRecordAdmin):
    list_display = ('record', 'outcome', 'test_date', 'recorded_at')


from .models import CertificateRequirementCompletion


@admin.register(CertificateRequirementCompletion)
class CertificateRequirementCompletionAdmin(admin.ModelAdmin):
    list_display = ('user', 'aircraft_category', 'aircraft_class', 'pathway', 'requirement', 'completed_on', 'recorded_at')
    list_filter = ('aircraft_category', 'aircraft_class', 'pathway')
    search_fields = ('user__username', 'requirement')
    readonly_fields = ('recorded_at',)


from .models import GroundTrainingRecord

@admin.register(GroundTrainingRecord)
class GroundTrainingRecordAdmin(TestingTrainingDeletionAdmin):
    list_display = ('endorsement', 'duration')
    search_fields = ('endorsement__user__username', 'endorsement__user__email')

    def get_deleted_objects(self, objs, request):
        # GroundTrainingRecord is a projection of its signed endorsement. Delete
        # both together rather than leaving a signed ground lesson out of totals.
        records = Endorsement.objects.filter(pk__in=[obj.endorsement_id for obj in objs])
        return super().get_deleted_objects(records, request)

    def delete_model(self, request, obj):
        admin.site._registry[Endorsement].delete_model(request, obj.endorsement)

    def delete_queryset(self, request, queryset):
        records = Endorsement.objects.filter(pk__in=queryset.values('endorsement_id'))
        admin.site._registry[Endorsement].delete_queryset(request, records)


from .models import TrainingNotification


@admin.register(TrainingNotification)
class TrainingNotificationAdmin(ReadOnlyRecordAdmin):
    list_display=('id','event','invitation','endorsement','created_at','sent_at','attempts','failed')
    list_filter=('event','failed')


from .models import TrainingParticipantReconciliation


@admin.register(TrainingParticipantReconciliation)
class TrainingParticipantReconciliationAdmin(ReadOnlyRecordAdmin):
    list_display=('user','requested_at','completed_at','last_attempt','attempts')
    search_fields=('user__username','user__email')


@admin.register(EndorsementInvitationDelivery)
class EndorsementInvitationDeliveryAdmin(ReadOnlyRecordAdmin):
    list_display = ('id', 'invitation', 'created_at', 'sent_at', 'cancelled_at', 'attempts', 'failed')
    list_filter = ('failed', 'resent')
