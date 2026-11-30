from django.urls import path
from profile.views import ProfileView, ProfileUpdateView, BillingStatusView, SettingsView

from .signature_views import SignatureCreateView, SignatureDeleteView, SignatureUpdateView

urlpatterns = [
    path('endorsement/update/', SignatureUpdateView.as_view(), name='signature_update'),
    path('signature_create', SignatureCreateView.as_view(), name='signature_create'),
    path('signature_delete/<int:pk>/', SignatureDeleteView.as_view(), name='signature_delete'),
    path('accounts/settings/', SettingsView.as_view(), name='settings'),
    path('accounts/profile/billing-status/', BillingStatusView.as_view(), name='billing_status'),
    path('accounts/profile/', ProfileView.as_view(), name='profile'),
    path('accounts/profile/update/<int:pk>/',
         ProfileUpdateView.as_view(), name='profile_update'),
]
