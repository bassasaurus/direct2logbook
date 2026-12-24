from django.urls import path
from .views import PDFView, pdf_status, marker_choices, marker_preview

urlpatterns = [
    path('pdf_output/markers/choices/', marker_choices, name='pdf_marker_choices'),
    path('pdf_output/markers/preview/', marker_preview, name='pdf_marker_preview'),
    path('pdf_output/status/<uuid:request_id>/', pdf_status, name='pdf_status'),
    path('pdf_output/<int:user_id>/', PDFView, name='pdf'),
]
