"""Instructor records and test metadata, using the same rules as Training on web."""
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from endorsement.models import Endorsement, EndorsementInvitation
from endorsement.instructor_records import (InstructorTestResultForm, tracks_test_result,
    retention_until, test_result_summary, gold_seal_progress, save_test_result, retained_instructor_records)
from endorsement.encryption import decrypt_payload
from endorsement.catalog import short_label
from logbook.date_formats import display_date
from .mobile_endorsements import snapshot


def require_enabled(user):
    if not user.profile.cfi_features_enabled:
        raise PermissionDenied('Enable Instructor Features in Settings.')


def result_schema(record,form=None):
    current = getattr(record,'test_result',None)
    initial = {'outcome':current.outcome if current else 'pending',
        'test_date':current.test_date.isoformat() if current and current.test_date else '',
        'first_attempt':current.first_attempt if current else False}
    form = form or InstructorTestResultForm(record=record,initial=initial)
    return {'values':initial,'choices':list(form.fields['outcome'].choices),
        'show_first_attempt':not form.fields['first_attempt'].widget.is_hidden,
        'valid':form.is_bound and form.is_valid(),'errors':form.errors.get_json_data() if form.is_bound else {},
        'lockable':bool(current and current.outcome in ('passed','failed') and current.test_date),
        'retain_until':display_date(retention_until(record))}


def statistics(user):
    return {'test_result_summary':test_result_summary(user),'gold_seal_progress':gold_seal_progress(user)}


@method_decorator(never_cache,name='dispatch')
class MobileInstructorView(APIView):
    permission_classes=[IsAuthenticated]

    def get(self,request):
        enabled = request.user.profile.cfi_features_enabled
        if request.query_params.get('availability')=='1' or not enabled:
            return Response({'enabled':enabled})
        items = retained_instructor_records(Endorsement.objects.filter(user=request.user)).select_related(
            'test_result','replacement','invalidation').prefetch_related('deliveries').order_by('-completed_date','-pk')
        page = Paginator(items,50).get_page(request.query_params.get('page'))
        rows = []
        for item in page:
            row=snapshot(item)
            row.update(retain_until=display_date(retention_until(item)),
                test_result=result_schema(item) if tracks_test_result(item) else None)
            rows.append(row)
        from .mobile_endorsements import pending_endorsements
        pending = pending_endorsements(request.user,issuing=True)
        return Response({'enabled':True,'endorsements':rows,'invitations':pending,'page':page.number,
            'pages':page.paginator.num_pages,**statistics(request.user)})


@method_decorator(never_cache,name='dispatch')
class MobileInstructorResultView(APIView):
    permission_classes=[IsAuthenticated]

    def record(self,request,pk):
        require_enabled(request.user)
        item=get_object_or_404(Endorsement.objects.select_related('test_result'),pk=pk,user=request.user,issuing_instructor=True)
        if not tracks_test_result(item):
            from django.http import Http404
            raise Http404('This endorsement does not track a test result.')
        return item

    def get(self,request,pk):
        item=self.record(request,pk)
        return Response({'id':item.pk,'title':item.get_kind_display(),'pilot_name':item.signed_data['document']['pilot_name'],
            **result_schema(item)})

    def post(self,request,pk):
        item=self.record(request,pk)
        if not isinstance(request.data,dict) or set(request.data)-{'action','fields'} or request.data.get('action') not in ('preview','save'):
            raise ValidationError('Choose Preview or Save.')
        values=request.data.get('fields')
        if not isinstance(values,dict) or set(values)-{'outcome','test_date','first_attempt'} or not isinstance(values.get('outcome'),str) or not isinstance(values.get('test_date',''),str) or type(values.get('first_attempt',False)) is not bool:
            raise ValidationError('Supply test result fields only.')
        form=InstructorTestResultForm(values,record=item)
        valid=form.is_valid()
        if request.data['action']=='preview' or not valid:
            return Response(result_schema(item,form),status=200 if request.data['action']=='preview' else 400)
        save_test_result(item,form.cleaned_data)
        item.refresh_from_db()
        return Response({**result_schema(item),'saved':True,**statistics(request.user)})


@method_decorator(never_cache,name='dispatch')
class MobileInstructorSigningView(APIView):
    permission_classes=[IsAuthenticated]

    def invitation(self,request,pk):
        require_enabled(request.user)
        row=get_object_or_404(EndorsementInvitation.objects.select_related('user','endorsement'),pk=pk,
            user=request.user,issuing_instructor=True)
        if not row.account_signing:
            from django.http import Http404
            raise Http404('Use the instructor email invitation for this request.')
        return row

    def response(self,row):
        if row.consumed_at:
            return {'signed':True,'endorsement':snapshot(row.endorsement)}
        if row.revoked_at or row.expires_at<=timezone.now():
            raise ValidationError('This signing request expired or was cancelled. Start a new request.')
        from endorsement.invitations import invitation_form
        from endorsement.endorsements import consent_for
        from endorsement.catalog import faa_designator
        from endorsement.draft_preview import draft_preview
        form=invitation_form(row,details_only=True)
        if not form.is_valid():
            raise ValidationError('Endorsement details need review. Start a new request.')
        return {'signed':False,'kind':form.cleaned_data['kind'],'title':short_label(form.cleaned_data['kind']),
            'designator':faa_designator(form.cleaned_data['kind']),'body':form.cleaned_data['expected_body'],
            'credentials':draft_preview(form)['credentials'],'consent':consent_for(form)}

    def get(self,request,pk):
        return Response(self.response(self.invitation(request,pk)))

    def post(self,request,pk):
        row=self.invitation(request,pk)
        if row.consumed_at: return Response(self.response(row))
        self.response(row)  # Apply the same expiry and immutable-draft checks as web.
        fields={'strokes','stroke_aspect_ratio','signed_at','signing_timezone','consent'}
        if not isinstance(request.data,dict) or set(request.data)-fields or request.data.get('consent') is not True:
            raise ValidationError('Draw your signature and confirm before signing.')
        from endorsement.invitations import invitation_form
        from endorsement.endorsements import sign_endorsement
        from django.core.exceptions import ValidationError as FormValidationError
        form=invitation_form(row,request.data)
        if not form.is_valid():
            return Response({'errors':form.errors.get_json_data(),'detail':'Draw your signature and confirm before signing.'},status=400)
        try: sign_endorsement(request.user,None,form,invitation=row,signing_actor=request.user)
        except FormValidationError as error: raise ValidationError(error.messages[0])
        row.refresh_from_db()
        return Response(self.response(row))
