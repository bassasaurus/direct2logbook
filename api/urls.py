from api.mobile_social_auth import MobileSocialChallengeView, MobileSocialSignInView
from api.mobile_onboarding import MobileOnboardingView
from .mobile_releases import MobileReleaseView
from .mobile_training_updates import TrainingUpdatesView
from .push_notifications import MobilePushDeviceView, TrainingPushOpenView
from .mobile_certificate_progress import MobileCertificateProgressView
from .mobile_ground_training import MobileGroundTrainingView, MobileGroundTrainingRecordView
from api.device_sessions import DeviceSessionUpgradeView, DeviceLogoutView
from api.mobile_endorsement_forms import MobileEndorsementFormView
from api.mobile_instructor import MobileInstructorView, MobileInstructorResultView, MobileInstructorSigningView
from api.instructor_settings import InstructorSettingsView
from api.mobile_lessons import MobileFlightLessonsView, MobileLessonFormView, MobileTrainingLessonsView, MobileLessonRecordView
from api.certificate_settings import PilotCertificateSettingsView
from api.flight_defaults import FlightDefaultsView
from api.flight_lesson_state import FlightLessonStatusView
from api.mobile_reminders import MobileRegulatoryPreferencesView
from api.mobile_reminders import (
    MobileMedicalPreferencesView, MobileMedicalWarningDismissView, MobileReminderDismissView, MobileRemindersView,
    MobileSavedRemindersView, MobileSavedReminderView, MobileReminderRestoreView,
)
from api.mobile_signature import MobileSignatureView
from api.mobile_profile import MobileProfileView
from api.distance_preference import DistancePreferenceView
from api.tailnumber_sync import MobileTailnumberSyncView
from api.mobile_recency import MobileRecencyView
from api.mobile_stats import MobileStatsView, MobileFlightStatisticsView, MobileMapReportView
from api.aircraft_default import MobileDefaultAircraftView
from django.urls import path
from api.token_auth import LimitedTokenAuthView

from api.airport_checks import RouteAirportCheckView
from api.aircraft_sync import MobileAircraftSyncView
from api.aircraft_flight_defaults import AircraftFlightDefaultsView
from api.mobile_sync import MobileSessionView, MobileFlightSyncView

from .mobile_endorsements import MobileEndorsementInvitationResendView, MobileEndorsementCatalogView, MobileEndorsementInvitationView, MobileTrainingEndorsementsView, MobileEndorsementsView, MobileEndorsementPDFView, MobileEndorsementRetryView

urlpatterns = [
    path('mobile/push-device/', MobilePushDeviceView.as_view(), name='mobile_push_device'),
    path('mobile/push-events/<uuid:pk>/', TrainingPushOpenView.as_view(), name='mobile_push_open'),
    path('mobile/training-updates/',TrainingUpdatesView.as_view(),name='mobile_training_updates'),
    path('mobile/certificate-progress/', MobileCertificateProgressView.as_view()),
    path('mobile/ground-training/', MobileGroundTrainingView.as_view()),
    path('mobile/ground-training/<int:pk>/', MobileGroundTrainingRecordView.as_view()),
    path('mobile/instructor/', MobileInstructorView.as_view(), name='mobile_instructor'),
    path('mobile/instructor/invitations/<int:pk>/sign/', MobileInstructorSigningView.as_view(), name='mobile_instructor_sign'),
    path('mobile/instructor/<int:pk>/result/', MobileInstructorResultView.as_view(), name='mobile_instructor_result'),
    path('mobile/endorsements/form/', MobileEndorsementFormView.as_view(), name='mobile_endorsement_form'),
    path('mobile/lessons/', MobileTrainingLessonsView.as_view(), name='mobile_training_lessons'),
    path('mobile/lessons/<int:pk>/', MobileLessonRecordView.as_view(), name='mobile_lesson_record'),
    path('mobile/flights/<int:flight_id>/lessons/', MobileFlightLessonsView.as_view(), name='mobile_flight_lessons'),
    path('mobile/flights/<int:flight_id>/lesson-form/', MobileLessonFormView.as_view(), name='mobile_lesson_form'),
    path('mobile/certificate-settings/', PilotCertificateSettingsView.as_view(), name='mobile_certificate_settings'),
    path('mobile/flights/lesson-status/', FlightLessonStatusView.as_view(), name='mobile_flight_lesson_status'),
    path('mobile/releases/', MobileReleaseView.as_view(), name='mobile_release'),
    path('mobile/device-session/', DeviceSessionUpgradeView.as_view(), name='mobile_device_session'),
    path('mobile/logout/', DeviceLogoutView.as_view(), name='mobile_logout'),
    path('mobile/instructor-settings/', InstructorSettingsView.as_view(), name='mobile_instructor_settings'),
    path('mobile/flight-defaults/', FlightDefaultsView.as_view(), name='mobile_flight_defaults'),
    path('mobile/endorsements/invitations/<int:pk>/resend/',MobileEndorsementInvitationResendView.as_view()),
    path('mobile/endorsements/catalog/', MobileEndorsementCatalogView.as_view()),
    path('mobile/endorsements/invite/', MobileEndorsementInvitationView.as_view()),
    path('mobile/flights/<int:flight_id>/endorsements/invite/', MobileEndorsementInvitationView.as_view()),
    path('mobile/endorsements/', MobileTrainingEndorsementsView.as_view()),
    path('mobile/flights/<int:flight_id>/endorsements/', MobileEndorsementsView.as_view()),
    path('mobile/endorsements/<int:pk>/pdf/', MobileEndorsementPDFView.as_view()),
    path('mobile/endorsements/<int:pk>/retry/', MobileEndorsementRetryView.as_view()),
    path('aircraft/<int:pk>/flight-defaults/', AircraftFlightDefaultsView.as_view(), name='aircraft_flight_defaults'),
    path('mobile/distance-preference/', DistancePreferenceView.as_view(), name='distance_preference'),
    path('mobile/reminders/preferences/', MobileRegulatoryPreferencesView.as_view(), name='mobile_regulatory_preferences'),
    path('mobile/reminders/', MobileRemindersView.as_view(), name='mobile_reminders'),
    path('mobile/reminders/manage/', MobileSavedRemindersView.as_view(), name='mobile_manage_reminders'),
    path('mobile/reminders/manage/<int:pk>/', MobileSavedReminderView.as_view(), name='mobile_manage_reminder'),
    path('mobile/reminders/manage/<int:pk>/restore/', MobileReminderRestoreView.as_view(), name='mobile_reminder_restore'),
    path('mobile/reminders/<int:pk>/dismiss/', MobileReminderDismissView.as_view(), name='mobile_reminder_dismiss'),
    path('mobile/reminders/medical/preferences/', MobileMedicalPreferencesView.as_view(), name='mobile_medical_preferences'),
    path('mobile/reminders/medical/dismiss/', MobileMedicalWarningDismissView.as_view(), name='mobile_medical_warning_dismiss'),
    path('mobile/signature/', MobileSignatureView.as_view(), name='mobile_signature'),
    path('mobile/auth/challenge/', MobileSocialChallengeView.as_view(), name='mobile_social_challenge'),
    path('mobile/auth/provider/', MobileSocialSignInView.as_view(), name='mobile_social_signin'),
    path('mobile/onboarding/', MobileOnboardingView.as_view(), name='mobile_onboarding'),
    path('mobile/profile/', MobileProfileView.as_view(), name='mobile_profile'),
    path('mobile/default-aircraft/', MobileDefaultAircraftView.as_view(), name='mobile_default_aircraft'),
    path('mobile/recency/', MobileRecencyView.as_view(), name='mobile_recency'),
    path('mobile/map-report/', MobileMapReportView.as_view(), name='mobile_map_report'),
    path('mobile/flight-statistics/', MobileFlightStatisticsView.as_view(), name='mobile_flight_statistics'),
    path('mobile/stats/', MobileStatsView.as_view(), name='mobile_stats'),
    path('mobile/tailnumber-sync/', MobileTailnumberSyncView.as_view(), name='mobile_tailnumber_sync'),
    path('mobile/route-airport-check/', RouteAirportCheckView.as_view(), name='mobile_route_airport_check'),
    path('mobile/aircraft-sync/', MobileAircraftSyncView.as_view(), name='mobile_aircraft_sync'),
    path('mobile/session/', MobileSessionView.as_view(), name='mobile_session'),
    path('mobile/flight-sync/', MobileFlightSyncView.as_view(), name='mobile_flight_sync'),
    path('token-auth/', LimitedTokenAuthView.as_view(),
         name='api_token_auth'),
]
