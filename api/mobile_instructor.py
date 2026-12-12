from endorsement.participants import issued,can_sign_on_device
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
        if request.query_params.get('section')=='lessons':
            from .mobile_lessons import lesson_snapshot
            items=issued(request.user,Endorsement.objects.filter(kind='LES')).select_related(
                'flight','replacement','invalidation','correction_request').order_by('-completed_date','-pk')
            page=Paginator(items,50).get_page(request.query_params.get('page'))
            pending=[]
            from .mobile_lessons import correction
            for row in issued(request.user,EndorsementInvitation.objects.filter(consumed_at__isnull=True,endorsement__isnull=True)).select_related('correction_request'):
                draft=decrypt_payload(row.encrypted_data,row.user_id)['invitation']
                changes=correction(row)
                if draft['kind']!='LES' or (row.revoked_at and not changes): continue
                pending.append({'id':row.pk,'kind':'LES','kind_label':row.endorsement_title,'flight_id':row.flight_id,'pilot_name':draft['pilot_name'],
                    'status':'Correction Requested' if changes else 'Invitation Expired' if row.expires_at<=timezone.now() else 'Awaiting Instructor Signature',
                    'can_edit':row.user_id==request.user.pk,'can_resend':row.user_id==request.user.pk and not row.revoked_at and not row.account_signing,
                    'can_sign_here':can_sign_on_device(request.user,row) and not row.revoked_at and row.expires_at>timezone.now(),
                    'correction_reason':changes.reason if changes else ''})
            return Response({'enabled':True,'invitations':pending,'lessons':[dict(lesson_snapshot(item),student=item.signed_data['document']['pilot_name'],date=item.completed_date) for item in page],
                'page':page.number,'pages':page.paginator.num_pages})
        items = retained_instructor_records(issued(request.user,Endorsement.objects.all())).select_related(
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
        item=get_object_or_404(issued(request.user,Endorsement.objects.select_related('test_result')),pk=pk)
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
        row=get_object_or_404(issued(request.user,EndorsementInvitation.objects.select_related('user','endorsement')),pk=pk)
        if not can_sign_on_device(request.user,row):
            from django.http import Http404
            raise Http404('Use the instructor email invitation for this request.')
        return row

    def response(self,row):
        if row.consumed_at:
            return {'signed':True,'endorsement':snapshot(row.endorsement)}
        if row.revoked_at or row.expires_at<=timezone.now():
            raise ValidationError('This signing request expired or was cancelled. Start a new request.')
        from endorsement.instructor_details import pending, details_form, SIGNER_FIELDS
        if pending(row):
            from .mobile_endorsement_forms import schema
            form = details_form(row, actor=getattr(self, 'signing_user', None))
            result = schema(form, form['kind'].value())
            return {'signed':False, 'needs_instructor_details':True,
                    'fields':[dict(field, hidden=False, readonly=False) for field in result['fields'] if field['name'] in SIGNER_FIELDS]}
        from endorsement.invitations import invitation_form
        from endorsement.documents import consent_for
        from endorsement.catalog import faa_designator
        from endorsement.draft_preview import draft_preview
        form=invitation_form(row,details_only=True)
        if not form.is_valid():
            raise ValidationError('Endorsement details need review. Start a new request.')
        return {'signed':False,'kind':form.cleaned_data['kind'],'title':short_label(form.cleaned_data['kind']),
            'display_title':row.endorsement_title,
            'designator':faa_designator(form.cleaned_data['kind']),'body':form.cleaned_data['expected_body'],
            'credentials':draft_preview(form)['credentials'],'consent':consent_for(form)}

    def get(self,request,pk):
        self.signing_user=request.user
        return Response(self.response(self.invitation(request,pk)))

    def post(self,request,pk):
        row=self.invitation(request,pk)
        if row.consumed_at: return Response(self.response(row))
        self.signing_user=request.user
        if isinstance(request.data,dict) and request.data.get('action')=='instructor_details':
            if set(request.data)-{'action','fields'} or not isinstance(request.data.get('fields'),dict):
                raise ValidationError('Supply instructor details only.')
            from endorsement.instructor_details import complete_details
            from django.core.exceptions import ValidationError as FormValidationError
            try: row=complete_details(row, request.data['fields'])
            except FormValidationError as error:
                return Response({'errors':getattr(error,'message_dict',{}), 'detail':'Complete the instructor details before signing.'},status=400)
            return Response(self.response(row))
        self.response(row)  # Apply the same expiry and immutable-draft checks as web.
        fields={'strokes','stroke_aspect_ratio','signed_at','signing_timezone','consent'}
        if not isinstance(request.data,dict) or set(request.data)-fields or request.data.get('consent') is not True:
            raise ValidationError('Draw your signature and confirm before signing.')
        from endorsement.invitations import invitation_form
        from endorsement.signing_service import sign_endorsement
        from django.core.exceptions import ValidationError as FormValidationError
        form=invitation_form(row,request.data)
        if not form.is_valid():
            return Response({'errors':form.errors.get_json_data(),'detail':'Draw your signature and confirm before signing.'},status=400)
        try: sign_endorsement(row.user,None,form,invitation=row,signing_actor=request.user)
        except FormValidationError as error: raise ValidationError(error.messages[0])
        row.refresh_from_db()
        return Response(self.response(row))
