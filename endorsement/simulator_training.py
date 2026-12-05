"""The pilot's simulator sessions and their signed lesson details."""
from django.core.paginator import Paginator
from flights.models import Flight
from .models import Endorsement
from .participants import accessible


def simulator_context(request):
    sessions=Flight.objects.filter(user=request.user,simulator=True).select_related(
        'aircraft_type','registration').order_by('-date','pk')
    page=Paginator(sessions,50).get_page(request.GET.get('simulators_page'))
    records={}
    for record in accessible(request.user,Endorsement.objects.filter(
            kind='LES',flight__in=page.object_list,invalidation__isnull=True,replacement__isnull=True)).order_by('-pk'):
        records.setdefault(record.flight_id,record)
    return {'simulator_page':page,'simulator_rows':[
        {'session':session,'lesson':records.get(session.pk)} for session in page.object_list]}
