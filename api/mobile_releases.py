"""Operator-published store releases; uploading a build alone never advertises it."""
import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

CHANNEL_HOSTS = {'testflight': 'testflight.apple.com', 'app_store': 'apps.apple.com', 'google_play': 'play.google.com'}


def version_parts(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}', value):
        raise ValueError('Use a version such as 0.32.0.')
    return tuple(map(int, value.split('.')))


def validate_release_url(channel, value):
    url = urlsplit(value)
    if url.scheme != 'https' or url.hostname != CHANNEL_HOSTS.get(channel) or url.username or url.password or url.port:
        raise ValidationError('Use the official HTTPS download link for this release channel.')


@method_decorator(never_cache, name='dispatch')
class MobileReleaseView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import MobileRelease
        channel = request.query_params.get('channel')
        try:
            installed_version = version_parts(request.query_params.get('version'))
            raw_build = request.query_params.get('build', '')
            if not re.fullmatch(r'\d{1,12}', raw_build) or channel not in CHANNEL_HOSTS:
                raise ValueError
            installed_build = int(raw_build)
        except (ValueError, TypeError):
            return Response({'detail': 'Provide a supported channel, version, and native build number.'}, status=400)
        release = MobileRelease.objects.filter(channel=channel, available=True).first()
        if channel == 'google_play':
            from allauth.account.models import EmailAddress
            from .models import AndroidBetaPublication, AndroidBetaTester
            verified = EmailAddress.objects.filter(user=request.user, verified=True).values_list('email', flat=True)
            tracks = AndroidBetaTester.objects.filter(active=True, email__in=verified).values_list('track', flat=True)
            beta = AndroidBetaPublication.objects.filter(track__in=tracks, published_at__isnull=False).order_by('-build').first()
            if beta:
                from .beta_emails import validate_publication
                try:
                    validate_publication(beta)
                    if not release or (version_parts(beta.version), beta.build) > (version_parts(release.version), release.build):
                        release = beta
                except (ValueError, ValidationError):
                    pass
        if not release:
            return Response({'available': False})
        # Fail closed if an operator bypassed model validation using a database update.
        try:
            latest = version_parts(release.version)
            validate_release_url(channel, release.download_url)
        except (ValueError, ValidationError):
            return Response({'available': False})
        if (latest, release.build) <= (installed_version, installed_build):
            return Response({'available': False})
        return Response({'available': True, 'channel': channel, 'version': release.version,
                         'build': release.build, 'download_url': release.download_url})
