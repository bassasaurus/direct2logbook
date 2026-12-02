"""Native presentation of the website's Part 61 calculations and confirmations."""
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from endorsement.certificate_progress import certificate_progress, certificate_completion
from endorsement.certificate_requirements import PROGRESS_CATEGORIES, normalize_selection, allowed_requirements
from endorsement.certificate_category_progress import category_context
from endorsement.models import CertificateRequirementCompletion

TITLES = {'private':'Private Pilot','instrument':'Instrument Rating','commercial':'Commercial Pilot','atp':'Airline Transport Pilot (ATP)'}
AIRPLANE_SOURCES = {'private':('61.109','61.103'),'instrument':('61.65','61.65'),'commercial':('61.129','61.123'),'atp':('61.159','61.153')}
NOTE = ('Part 61 helper only. Logged totals and estimated route distances do not certify eligibility. '
        'Confirm towered-airport operations, full-stop day landings, training purpose, and other conditions '
        'not recorded in your logbook. Night full stops use the recorded count. Opening balances are excluded. '
        'Mark Completed records your confirmation; it does not create an instructor endorsement.')


def progress_snapshot(user, category='A', aircraft_class='', pathway=''):
    category, aircraft_class, pathway = normalize_selection(category, aircraft_class, pathway)
    progress=certificate_progress(user,category,aircraft_class=aircraft_class,pathway=pathway)
    completed=certificate_completion(progress)
    context=category_context(progress,completed,category,aircraft_class,pathway)
    metadata={section['key']:section for section in context['certificate_sections']}
    def flight(value):
        return {key:value[key] for key in ('pk','logbook_number','date','route')} if value else None
    sections=[]
    for key,rows in progress.items():
        source=metadata.get(key,{})
        requirement,eligibility=AIRPLANE_SOURCES.get(key,('61','61'))
        sections.append({'key':key,'title':TITLES[key],'complete':completed[key],
            'source_url':source.get('source_url',f'https://www.ecfr.gov/current/title-14/section-{requirement}'),
            'eligibility_url':source.get('eligibility_url',f'https://www.ecfr.gov/current/title-14/section-{eligibility}'),
            'rows':[{**{name:row.get(name) for name in ('key','label','required','logged','note','remaining','met','review','manual','completed_on','can_mark','confirmation_required','is_test_confirmation')},
                     'flight':flight(row.get('flight')),'other_flights':[flight(value) for value in row.get('other_flights',[])]} for row in rows]})
    return {'category':category,'aircraft_class':aircraft_class,'pathway':pathway,'categories':PROGRESS_CATEGORIES,
        'classes':context['progress_class_choices'],'pathways':context['progress_path_choices'],
        'sections':sections,'note':NOTE,'unsupported':context['unsupported_certificates']}


@method_decorator(never_cache,name='dispatch')
class MobileCertificateProgressView(APIView):
    permission_classes=[IsAuthenticated]

    def get(self,request):
        values=request.query_params
        if values.get('category','A') not in dict(PROGRESS_CATEGORIES):
            return Response({'detail':'Choose a supported category.'},status=400)
        return Response(progress_snapshot(request.user,values.get('category','A'),values.get('aircraft_class',''),values.get('pathway','')))

    def post(self,request):
        data=request.data
        names={'category','aircraft_class','pathway','requirement','action'}
        if not isinstance(data,dict) or set(data)-names or any(not isinstance(value,str) for value in data.values()):
            return Response({'detail':'Choose a requirement and action.'},status=400)
        category=data.get('category','');cls=data.get('aircraft_class','');path=data.get('pathway','')
        requirement=data.get('requirement');action=data.get('action')
        if category not in dict(PROGRESS_CATEGORIES) or requirement not in allowed_requirements(category,cls,path) or action not in ('complete','clear'):
            return Response({'detail':'Choose a valid requirement and category.'},status=400)
        with transaction.atomic():
            owner=dict(user=request.user,aircraft_category=category,aircraft_class=cls,pathway=path,requirement=requirement)
            if action=='complete':CertificateRequirementCompletion.objects.update_or_create(**owner,defaults={'completed_on':timezone.localdate()})
            else:CertificateRequirementCompletion.objects.filter(**owner).delete()
            return Response(progress_snapshot(request.user,category,cls,path))
