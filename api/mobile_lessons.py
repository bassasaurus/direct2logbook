from endorsement.participants import received, accessible
"""Native lesson UI backed by the same Django forms and signing workflow as web."""
from uuid import UUID
from datetime import timezone as datetime_timezone
from django import forms
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.models import Flight
from logbook.date_formats import display_date
from endorsement.models import Endorsement, EndorsementInvitation
from endorsement.endorsements import EndorsementForm
from endorsement.encryption import decrypt_payload
from endorsement.invitations import send_invitation
from endorsement.draft_preview import draft_preview
from endorsement.templatetags.endorsement_display import training_body

FORM_FIELDS = ('completed_date','aircraft_model','pilot_name','pilot_certificate','pilot_email',
    'detail_1','instructor_name','instructor_certificate','issuer_role','instructor_date_type',
    'instructor_end_date','instructor_email','correction_reason')


def owned_flight(user, pk):
    return get_object_or_404(Flight.objects.select_related('aircraft_type','user'), pk=pk, user=user)


def correction(source):
    item = getattr(source, 'correction_request', None)
    return item if item and not item.resolved_at else None


def lesson_snapshot(item):
    data = item.signed_data
    document = data['document']
    previous = hasattr(item, 'replacement') or hasattr(item, 'invalidation')
    from endorsement.rendering import render_signature
    credentials = f"Instructor: {document['instructor_name']} | Certificate / Authorization {document['instructor_certificate']}"
    if document.get('instructor_end_date'):
        credentials += f"\n{document.get('instructor_date_type','')} {display_date(document['instructor_end_date'])}"
    request = correction(item)
    signed_at = parse_datetime(data['signed_at']).astimezone(datetime_timezone.utc)
    return {'id': item.pk, 'title': item.display_title, 'lesson_number': item.lesson_number, 'flight_number': item.flight_number,
        'status': 'Previous Version' if previous else 'Signed', 'is_current':not previous, 'body': training_body(data['body'],'LES'),
        'credentials': credentials, 'signature': render_signature(data['strokes'],data['aspect_ratio']),
        'signed_at': f"{display_date(signed_at)} {signed_at.strftime('%H:%M')} UTC", 'fingerprint': item.fingerprint,
        'can_replace': bool(item.flight_id) and not hasattr(item,'replacement'),
        'correction_reason': request.reason if request else ''}


def lesson_group(item, serialize, known=None, viewer=None):
    """Keep the immutable prior versions with the lesson that supersedes them."""
    group = serialize(item)
    history = []
    seen = {item.pk}
    current = item
    while current.supersedes_id and current.supersedes_id not in seen:
        pk = current.supersedes_id
        seen.add(pk)
        current = (known or {}).get(pk) or Endorsement.objects.select_related(
            'replacement','invalidation','correction_request').filter(pk=pk,user=item.user_id,kind='LES').first()
        if current is None or (viewer and not accessible(viewer,Endorsement.objects.filter(pk=current.pk)).exists()):
            break
        history.append(serialize(current))
    group['previous_lessons'] = history
    return group


@method_decorator(never_cache, name='dispatch')
class MobileFlightLessonsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, flight_id):
        flight = owned_flight(request.user, flight_id)
        signed = list(flight.endorsements.filter(user=request.user,kind='LES').select_related(
            'invalidation','replacement','correction_request').order_by('-lesson_number'))
        known = {item.pk:item for item in signed}
        snapshots = {item.pk:lesson_snapshot(item) for item in signed}
        pending = []
        for row in flight.signing_invitations.filter(user=request.user,consumed_at__isnull=True).select_related('correction_request').order_by('-created_at'):
            draft = decrypt_payload(row.encrypted_data,row.user_id)['invitation']
            if draft.get('kind') != 'LES':
                continue
            changes = correction(row)
            if row.revoked_at and not changes:
                continue
            from endorsement.participants import can_sign_on_device
            pending.append({'id':row.pk, 'status':'Correction Requested' if changes else 'Expired' if row.expires_at <= timezone.now() else 'Awaiting Instructor Signature',
                'issuing':row.issuing_instructor, 'signing_method':'account' if row.account_signing else 'email',
                'can_sign_here':can_sign_on_device(request.user,row),
                'can_edit':True, 'can_resend':not row.revoked_at and not row.account_signing,
                'correction_reason':changes.reason if changes else ''})
        return Response({'schema_version':1, 'flight':{'id':flight.pk,'index':flight.logbook_number,
            'date':display_date(flight.date),'aircraft':str(flight.aircraft_type)},
            'lessons':list(snapshots.values()),
            'lesson_groups':[lesson_group(item,lambda row:snapshots.get(row.pk) or lesson_snapshot(row),known)
                for item in signed if not hasattr(item,'replacement')], 'invitations':pending,
            'can_add':not flight.has_signed_lesson and not pending})


class ContextSerializer(serializers.Serializer):
    edit_invitation_id = serializers.IntegerField(min_value=1,required=False)
    replace_id = serializers.IntegerField(min_value=1,required=False)
    issuing_instructor = serializers.BooleanField(required=False,default=False)

    def validate(self, data):
        if data.get('edit_invitation_id') and data.get('replace_id'):
            raise serializers.ValidationError('Choose one lesson to correct.')
        return data


def lesson_form(user, flight, context, submitted=None):
    if context.get('issuing_instructor'):
        from .mobile_instructor import require_enabled
        require_enabled(user)
    initial = {'kind':'LES','issuing_instructor':context.get('issuing_instructor',False),'instructor_details_pending':not context.get('issuing_instructor',False)}
    editing = changes = None
    original = None
    retry = None
    if isinstance(submitted,dict):
        try:
            submission = UUID(str(submitted.get('submission_id','')))
            retry = EndorsementInvitation.objects.filter(user=user,flight=flight,submission_id=submission).first()
        except (ValueError,TypeError):
            pass
    if context.get('edit_invitation_id'):
        invitation = get_object_or_404(EndorsementInvitation,user=user,flight=flight,pk=context['edit_invitation_id'])
        draft = decrypt_payload(invitation.encrypted_data,user.pk)['invitation']
        changes = correction(invitation)
        if draft.get('kind') != 'LES' or invitation.consumed_at or invitation.endorsement_id or (invitation.revoked_at and not changes and not retry):
            raise serializers.ValidationError('This lesson request is no longer editable. Refresh Lesson Details.')
        initial.update(draft)
        initial.pop('submission_id',None)
        editing = invitation if not invitation.revoked_at else None
    if context.get('replace_id'):
        original = get_object_or_404(Endorsement,user=user,flight=flight,kind='LES',pk=context['replace_id'])
        if hasattr(original,'replacement'):
            raise serializers.ValidationError('This lesson already has a replacement. Refresh Lesson Details.')
        document = original.signed_data['document']
        initial.update({key:value for key,value in document.items() if key in EndorsementForm.base_fields})
        initial.update(document.get('details',{}))
        initial.update(supersedes=original.pk, correction_reason='')
    # Dates, aircraft and correlation always come from the saved flight.
    initial.update(kind='LES',flight_index=flight.pk,completed_date=flight.date,aircraft_model=str(flight.aircraft_type))
    unbound = EndorsementForm(user=user,flight=flight,initial=initial,details_only=True,origin='flight')
    if submitted is not None:
        if not isinstance(submitted,dict) or set(submitted)-set(FORM_FIELDS)-{'submission_id'}:
            raise serializers.ValidationError('Supply lesson fields only.')
        try:
            UUID(str(submitted.get('submission_id','')))
        except (ValueError,TypeError):
            raise serializers.ValidationError('Reload the lesson form before sending.')
        data = {name:unbound[name].value() for name in FORM_FIELDS if name in unbound.fields}
        data.update(submitted)
        data.update(kind='LES',flight_index=flight.pk,completed_date=flight.date,aircraft_model=str(flight.aircraft_type),
            supersedes=initial.get('supersedes'),issuing_instructor=initial.get('issuing_instructor',False),instructor_details_pending=initial.get('instructor_details_pending',False) and not all(data.get(key) for key in ('instructor_name','instructor_certificate')))
        form = EndorsementForm(data,user=user,flight=flight,details_only=True,origin='flight')
    else:
        form = unbound
    form.editing_invitation = editing
    form.correction_request = changes
    return form


def form_schema(form):
    fields = []
    for name in FORM_FIELDS:
        if name not in form.fields or (name=='correction_reason' and not form.initial.get('supersedes') and not form.data.get('supersedes')):
            continue
        field = form.fields[name]
        value = form[name].value()
        value = value.isoformat() if hasattr(value,'isoformat') else value or ''
        choices = list(field.choices) if isinstance(field,forms.ChoiceField) else []
        readonly = name in ('completed_date','aircraft_model') or bool(choices and len(choices)==1)
        kind = 'choice' if choices else 'month' if name=='instructor_end_date' else 'multiline' if name in ('detail_1','correction_reason') else 'email' if isinstance(field,forms.EmailField) else 'text'
        fields.append({'name':name,'label':field.label,'required':field.required,'value':value,
            'hidden':form.instructor_details_pending and name in ('instructor_name','instructor_certificate','instructor_date_type','instructor_end_date','issuer_role'),
            'section':'pilot' if name.startswith('pilot_') else 'instructor' if name.startswith('instructor_') or name=='issuer_role' else 'training',
            'display_value':display_date(value) if name=='completed_date' else value,
            'type':kind,'choices':choices,'readonly':readonly,'max_length':getattr(field,'max_length',None)})
    preview = draft_preview(form)
    from endorsement.record_names import training_record_title
    return {'schema_version':1,'title':training_record_title(form.selected_flight.logbook_number if form.selected_flight else None),'submission_id':str(form['submission_id'].value()),
        'fields':fields,'valid':form.is_bound and form.is_valid(),
        'errors':form.errors.get_json_data() if form.is_bound else {},
        'preview_body':training_body(preview['body'],'LES'),'preview_credentials':preview['credentials'],
        'instructor_features_enabled':bool(form.user.profile.cfi_features_enabled),'issuing_instructor':bool(form['issuing_instructor'].value())}


@method_decorator(never_cache, name='dispatch')
class MobileLessonFormView(APIView):
    permission_classes = [IsAuthenticated]

    def context(self, data):
        value = ContextSerializer(data=data)
        value.is_valid(raise_exception=True)
        return value.validated_data

    def get(self, request, flight_id):
        flight = owned_flight(request.user,flight_id)
        form = lesson_form(request.user,flight,self.context(request.query_params))
        return Response(form_schema(form))

    def post(self, request, flight_id):
        if not isinstance(request.data,dict) or set(request.data)-{'action','context','fields','signing_method'} or request.data.get('action') not in ('preview','invite'):
            raise serializers.ValidationError('Choose Preview or Send Invitation.')
        method=request.data.get('signing_method','email')
        if method not in ('email','account'):
            raise serializers.ValidationError('Choose a signing method.')
        flight = owned_flight(request.user,flight_id)
        context = self.context(request.data.get('context',{}))
        form = lesson_form(request.user,flight,context,request.data.get('fields',{}))
        valid = form.is_valid()
        if request.data['action']=='preview' or not valid:
            return Response(form_schema(form),status=200 if request.data['action']=='preview' else 400)
        if method=='account' and not form.cleaned_data.get('issuing_instructor'):
            raise serializers.ValidationError('Sign On This Device requires instructor mode.')
        # Signed lessons need a separate signed replacement, never an in-place edit.
        original = getattr(form, 'original', None)
        replacing_this_flight = original is not None and original.kind == 'LES' and original.flight_id == flight.pk
        if flight.has_signed_lesson and not replacing_this_flight:
            existing = EndorsementInvitation.objects.filter(user=request.user,flight=flight,submission_id=form.cleaned_data['submission_id']).exists()
            if not existing:
                return Response({'detail':'Use Replace Lesson Details for this signed flight.'},status=409)
        try:
            invitation = send_invitation(request.user,form,request.build_absolute_uri,signing_method=method)
        except ValidationError as error:
            return Response({'detail':error.messages[0]},status=400)
        except Exception:
            return Response({'detail':'Invitation could not be emailed. Your details are still here; try again.'},status=503)
        return Response({'invitation_id':invitation.pk,'status':'Awaiting Instructor Signature'})


@method_decorator(never_cache, name='dispatch')
class MobileTrainingLessonsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.core.paginator import Paginator
        items = received(request.user,Endorsement.objects.filter(kind='LES',replacement__isnull=True)).select_related(
            'invalidation','replacement').order_by('-lesson_number')
        page = Paginator(items,50).get_page(request.query_params.get('page'))
        def summary(item):
            previous = hasattr(item,'replacement') or hasattr(item,'invalidation')
            return {'id':item.pk,'flight_id':item.flight_id if item.flight_id and item.flight.user_id==request.user.pk else None,'flight_number':item.flight_number,
                'title':item.display_title,'lesson_number':item.lesson_number,'date':display_date(item.completed_date),
                'status':'Previous Version' if previous else 'Signed','is_current':not previous}
        rows = [lesson_group(item,summary,viewer=request.user) for item in page]
        pending = []
        invitations = received(request.user,EndorsementInvitation.objects.filter(consumed_at__isnull=True,flight__isnull=False)).select_related('flight','correction_request').order_by('-created_at')
        for row in invitations:
            draft = decrypt_payload(row.encrypted_data,row.user_id)['invitation']
            changes = correction(row)
            if draft.get('kind') != 'LES' or (row.revoked_at and not changes):
                continue
            pending.append({'id':row.pk,'flight_id':row.flight_id if row.flight.user_id==request.user.pk else None,'flight_number':row.flight.logbook_number,
                'date':display_date(row.flight.date),'status':'Correction Requested' if changes else
                    'Expired' if row.expires_at<=timezone.now() else 'Awaiting Instructor Signature'})
        return Response({'lessons':rows,'invitations':pending,'page':page.number,'pages':page.paginator.num_pages})


@method_decorator(never_cache, name='dispatch')
class MobileLessonRecordView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        item = get_object_or_404(accessible(request.user,Endorsement.objects.select_related('invalidation','replacement','correction_request')),
            kind='LES',pk=pk)
        return Response(lesson_snapshot(item))
