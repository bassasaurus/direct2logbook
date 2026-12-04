from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.views import APIView
from rest_framework.authentication import SessionAuthentication
from rest_framework.settings import api_settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError,PermissionDenied
from rest_framework.response import Response
from endorsement.live_updates import SECTIONS,training_revision


@method_decorator(never_cache,name='dispatch')
class TrainingUpdatesView(APIView):
    permission_classes=[IsAuthenticated]
    authentication_classes=[*api_settings.DEFAULT_AUTHENTICATION_CLASSES,SessionAuthentication]

    def get(self,request):
        section=request.query_params.get('section','')
        if section not in SECTIONS: raise ValidationError('Choose a Training list.')
        if SECTIONS[section][0] and not request.user.profile.cfi_features_enabled:
            raise PermissionDenied('Enable Instructor Features in Settings.')
        return Response({'schema_version':1,'account_id':request.user.pk,'section':section,'revision':training_revision(request.user,section)})
