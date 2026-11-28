from django.urls import path
from .views import SignatureCreateView, SignatureDeleteView, SignatureUpdateView

from .endorsement_views import create_endorsement, endorsement_detail, download_endorsement, resend_endorsement

urlpatterns = [
    path('flights/logbook/<int:flight_id>/endorsements/add/', create_endorsement, name='endorsement_create'),
    path('endorsements/<int:pk>/', endorsement_detail, name='endorsement_detail'),
    path('endorsements/<int:pk>/pdf/', download_endorsement, name='endorsement_pdf'),
    path('endorsements/<int:pk>/resend/', resend_endorsement, name='endorsement_resend'),
    path('signature/update/', SignatureUpdateView.as_view(), name='signature_update'),

    path('signature_create',
         SignatureCreateView.as_view(), name='signature_create'),
    path('signature_delete/<int:pk>/',
         SignatureDeleteView.as_view(), name='signature_delete'),
]
