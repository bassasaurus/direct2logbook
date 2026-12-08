from django.urls import path
from .endorsement_views import instructor_endorsement_review, pilot_endorsement_correction, remember_creation_role
from .endorsement_views import instructor_solo_rescission, instructor_solo_rescission_confirm

from .endorsement_views import endorsement_list, create_endorsement, endorsement_detail, download_endorsement, resend_endorsement, endorsement_audit, revoke_invitation, sign_invitation, preview_endorsement, resend_signing_invitation, invalidate_endorsement, invitation_status, endorsement_status

from .endorsement_views import instructor_test_result, sign_here, correct_lesson_flight

from .certificate_views import complete_requirement

urlpatterns = [
    path('training/endorsements/creation-role/', remember_creation_role, name='endorsement_creation_role'),
    path('training/certificates/completion/', complete_requirement, name='certificate_requirement_completion'),
    path('training/invitations/<int:pk>/sign/', sign_here, name='endorsement_sign_here'),
    path('training/cfi/<int:pk>/result/', instructor_test_result, name='instructor_test_result'),
    path('training/endorsements/status/', endorsement_status, name='endorsement_status'),
    path('training/solo/confirm/<str:token>/',instructor_solo_rescission_confirm,name='instructor_solo_rescission_confirm'),
    path('training/solo/<str:token>/',instructor_solo_rescission,name='instructor_solo_rescission'),
    path('training/review/<str:token>/',instructor_endorsement_review,name='instructor_endorsement_review'),
    path('training/corrections/<int:pk>/',pilot_endorsement_correction,name='pilot_endorsement_correction'),
    path('training/invitations/status/', invitation_status, name='endorsement_invitation_status'),
    path('endorsements/<int:pk>/invalidate/', invalidate_endorsement, name='endorsement_invalidate'),
    path('training/invitations/<int:pk>/resend/',resend_signing_invitation,name='endorsement_invitation_resend'),
    path('training/endorsements/preview/', preview_endorsement, name='endorsement_preview'),
    path('training/sign/<str:token>/', sign_invitation, name='endorsement_sign_invitation'),
    path('training/endorsements/<int:corrects_id>/correct/', create_endorsement, name='endorsement_correct'),
    path('training/invitations/<int:edit_invitation_id>/edit/', create_endorsement, name='endorsement_invitation_edit'),
    path('training/invitations/<int:pk>/cancel/', revoke_invitation, name='endorsement_invitation_cancel'),
    path('endorsements/<int:pk>/audit/', endorsement_audit, name='endorsement_audit'),
    path('training/lessons/<int:pk>/correct-flight/', correct_lesson_flight, name='lesson_correct_flight'),
    path('training/', endorsement_list, name='training'),
    path('training/instructor/', endorsement_list, {'instructor_destination': True}, name='instructor_records'),
    path('training/endorsements/', endorsement_list, {'catalog_destination': True}, name='endorsement_catalog'),
    path('training/endorsements/add/', create_endorsement, name='endorsement_new'),
    path('endorsements/', endorsement_list, name='endorsement_list'),
    path('flights/logbook/<int:flight_id>/endorsements/add/', create_endorsement, name='endorsement_create'),
    path('endorsements/<int:pk>/', endorsement_detail, name='endorsement_detail'),
    path('endorsements/<int:pk>/pdf/', download_endorsement, name='endorsement_pdf'),
    path('endorsements/<int:pk>/resend/', resend_endorsement, name='endorsement_resend'),
]
