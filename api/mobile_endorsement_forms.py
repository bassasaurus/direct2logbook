"""Native Training forms use the existing Django endorsement rules and invitations."""
from uuid import UUID
from datetime import date
from django import forms
from django.shortcuts import get_object_or_404
from endorsement.models import EndorsementInvitation, Endorsement
from endorsement.encryption import decrypt_payload
from django.core.exceptions import ValidationError
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from endorsement.catalog import CATALOG, field_specs, presentation, short_label, faa_designator
from endorsement.endorsements import EndorsementForm
from endorsement.draft_preview import draft_preview
from endorsement.invitations import send_invitation
from endorsement.catalog_api import catalog_response
from logbook.date_formats import display_date

BASE_FIELDS = ('completed_date','aircraft_model','platform','category','pilot_name','pilot_grade',
    'pilot_certificate','pilot_email','instructor_name','instructor_certificate',
    'instructor_date_type','instructor_end_date','instructor_email')


def display_month(value):
    try:
        return date.fromisoformat(str(value)[:7]+'-01').strftime('%b %Y')
    except (TypeError, ValueError):
        return ''


def schema(form, kind):
    specs = {row['name']:row for row in field_specs(kind)}
    entry = CATALOG[kind]
    labels = presentation(kind)
    values = form.data if form.is_bound else {name:form[name].value() for name in form.fields}
    role = values.get('issuer_role') or entry['issuer']
    needs_date = kind in ('BFR','IPC') or role == 'flight_instructor'
    fields = []
    test_fields = [name for name,spec in specs.items() if spec.get('placement')=='test']
    authorization = [name for name,spec in specs.items() if spec.get('placement')=='authorization']
    details = [name for name in specs if name not in test_fields+authorization+['issuer_role']]
    order = [*test_fields,'completed_date','aircraft_model',*authorization,'platform','category',
        'pilot_name','pilot_grade','pilot_certificate','pilot_email',*details,
        'instructor_name','instructor_certificate','issuer_role','instructor_date_type',
        'instructor_end_date','instructor_email']
    for name in order:
        if name not in form.fields:
            continue
        field = form.fields[name]
        spec = specs.get(name,{})
        hidden = bool(spec.get('hidden') or spec.get('derived_from'))
        hidden |= name == 'aircraft_model' and not (kind == 'IPC' or '{aircraft_model}' in entry['body'])
        hidden |= name == 'platform' and kind not in ('BFR','IPC')
        hidden |= name == 'category' and kind != 'IPC'
        hidden |= name == 'pilot_grade' and not labels['shows_pilot_grade']
        hidden |= name in ('instructor_date_type','instructor_end_date') and not (needs_date or entry.get('show_optional_signer_date'))
        condition = spec.get('visible_when')
        condition_active = not condition or values.get(condition['field']) in condition['values']
        hidden |= not condition_active
        hidden |= form.instructor_details_pending and name in ('instructor_name','instructor_certificate','instructor_date_type','instructor_end_date','issuer_role')
        value = form[name].value()
        value = value.isoformat() if hasattr(value,'isoformat') else value if value is not None else ''
        choices = list(field.choices) if isinstance(field,forms.ChoiceField) else []
        if not form.is_bound and value == '' and choices and choices[0][0]:
            value = choices[0][0]
        field_type = 'month' if name == 'instructor_end_date' else 'date' if isinstance(field,forms.DateField) else 'choice' if choices else 'multiline' if isinstance(field.widget,forms.Textarea) else 'email' if isinstance(field,forms.EmailField) else 'number' if isinstance(field,(forms.IntegerField,forms.DecimalField)) else 'text'
        required = field.required or name == 'completed_date' or (condition_active and spec.get('required_when_visible',False))
        required |= name == 'platform' and kind in ('BFR','IPC')
        required |= name in ('category','aircraft_model') and kind == 'IPC'
        if name == 'instructor_end_date': required = needs_date
        section = 'pilot' if name.startswith('pilot_') or (kind in ('A14','LES','GND') and name in details) or name=='aircraft_model' else 'instructor' if name.startswith('instructor_') or name == 'issuer_role' else 'details' if name in details else 'training'
        fields.append({'name':name,'label':field.label,'required':required,'hidden':hidden,'value':value,
            'section':section,
            'choices':choices,'type':field_type,'readonly':bool(form['issuing_instructor'].value()) and name in ('instructor_date_type','instructor_end_date'),'max_length':getattr(field,'max_length',None),
            'max_today':name=='completed_date' or bool(spec.get('on_or_before_endorsement')),
            'placeholder':'##.#' if isinstance(field,forms.DecimalField) else '#' if isinstance(field,forms.IntegerField) else field.label,
            'display_value':display_month(value) if field_type=='month' else ''})
    draft = draft_preview(form)
    return {'title':short_label(kind),'designator':faa_designator(kind),'instructor_heading':labels['signer_section_label'],'submission_id':str(form['submission_id'].value()),
        'fields':fields,'valid':form.is_bound and form.is_valid(),'errors':form.errors.get_json_data() if form.is_bound else {},
        'preview_body':draft['body'],'preview_credentials':draft['credentials'],
        'authorization_preview':form.authorization_preview() if form.is_bound else None}


@method_decorator(never_cache,name='dispatch')
class MobileEndorsementFormView(APIView):
    permission_classes = [IsAuthenticated]

    def form(self, request, kind, fields=None, issuing=False, edit_id=None, replace_id=None):
        if issuing:
            from .mobile_instructor import require_enabled
            require_enabled(request.user)
        allowed = {row['kind'] for row in catalog_response(request.user)['catalog']} | {'GND'}
        if not isinstance(kind,str) or kind not in allowed or kind == 'LES':
            raise ValidationError('Choose an available Training endorsement.')
        origin = 'ground' if kind == 'GND' else 'training'
        initial_data = {'kind':kind,'issuing_instructor':issuing,'instructor_details_pending':not issuing}
        if replace_id is not None:
            if kind != 'GND' or edit_id is not None:
                raise ValidationError('Choose a ground training record to replace.')
            try: replace_id = int(replace_id)
            except (ValueError,TypeError): raise ValidationError('Choose a ground training record to replace.')
            original=get_object_or_404(Endorsement,user=request.user,pk=replace_id,kind='GND',issuing_instructor=issuing)
            if hasattr(original,'replacement'):
                raise ValidationError('This record already has a replacement.')
            document=original.signed_data['document']
            initial_data.update({name:value for name,value in document.items() if name in EndorsementForm.base_fields})
            initial_data.update(document['details'],supersedes=original.pk)
        invitation = changes = None
        if edit_id is not None:
            try: edit_id = int(edit_id)
            except (ValueError,TypeError): raise ValidationError('Choose an endorsement request to edit.')
            invitation = get_object_or_404(EndorsementInvitation,user=request.user,pk=edit_id)
            draft = decrypt_payload(invitation.encrypted_data,request.user.pk)['invitation']
            from .mobile_lessons import correction
            changes = correction(invitation)
            if invitation.consumed_at or invitation.endorsement_id or draft['kind'] != kind or invitation.issuing_instructor != issuing or invitation.flight_id:
                raise ValidationError('This endorsement request is no longer editable. Refresh Training.')
            # A resolved request can only replay its already-created submission.
            retry = False
            if isinstance(fields,dict):
                try:
                    submission = UUID(str(fields.get('submission_id','')))
                    retry = EndorsementInvitation.objects.filter(user=request.user,submission_id=submission).exists()
                except (ValueError,TypeError): pass
            if invitation.revoked_at and not changes and not retry:
                raise ValidationError('This endorsement request is no longer editable. Refresh Training.')
            initial_data.update(draft)
            initial_data.pop('submission_id',None)
        initial = EndorsementForm(user=request.user,initial=initial_data,details_only=True,origin=origin)
        initial.editing_invitation = invitation if invitation and not invitation.revoked_at else None
        initial.correction_request = changes
        if fields is None: return initial
        names = set(BASE_FIELDS) | {row['name'] for row in field_specs(kind)} | {'submission_id', 'supersedes', 'correction_reason'}
        if not isinstance(fields,dict) or set(fields)-names or any(value is not None and not isinstance(value,(str,int,float)) for value in fields.values()):
            raise ValidationError('Supply endorsement fields only.')
        try: UUID(str(fields.get('submission_id','')))
        except (ValueError,TypeError): raise ValidationError('Reload the form before sending.')
        data = {name:initial[name].value() for name in names if name in initial.fields}
        data.update(fields)
        data.update(kind=kind,issuing_instructor=issuing,instructor_details_pending=not issuing and not all(data.get(key) for key in ('instructor_name','instructor_certificate')),flight_index='',supersedes=initial_data.get('supersedes',''))
        form = EndorsementForm(data,user=request.user,details_only=True,origin=origin)
        form.editing_invitation = initial.editing_invitation
        form.correction_request = changes
        return form

    def presentation(self,request,form,kind):
        result=schema(form,kind)
        profile=request.user.profile
        result.update(instructor_features_enabled=bool(profile.cfi_features_enabled),
                      issuing_instructor=bool(form['issuing_instructor'].value()),ground=kind=='GND')
        return result

    def get(self,request):
        kind = request.query_params.get('kind')
        try: form = self.form(request,kind,issuing=request.query_params.get('issuing_instructor')=='1',edit_id=request.query_params.get('edit_invitation_id'),replace_id=request.query_params.get('replace_id'))
        except ValidationError as error: return Response({'detail':error.messages[0]},status=400)
        return Response(self.presentation(request,form,kind))

    def post(self,request):
        if not isinstance(request.data,dict) or set(request.data)-{'kind','action','fields','issuing_instructor','signing_method','edit_invitation_id','replace_id'} or request.data.get('action') not in ('preview','invite') or type(request.data.get('issuing_instructor',False)) is not bool:
            return Response({'detail':'Choose Preview or Send Invitation.'},status=400)
        kind = request.data.get('kind')
        method=request.data.get('signing_method','email')
        if method not in ('email','account') or (method=='account' and not request.data.get('issuing_instructor')):
            return Response({'detail':'Sign Here is available only for your own instructor endorsements.'},status=400)
        try: form = self.form(request,kind,request.data.get('fields',{}),issuing=request.data.get('issuing_instructor',False),edit_id=request.data.get('edit_invitation_id'),replace_id=request.data.get('replace_id'))
        except ValidationError as error: return Response({'detail':error.messages[0]},status=400)
        valid = form.is_valid()
        if request.data['action']=='preview' or not valid:
            return Response(self.presentation(request,form,kind),status=200 if request.data['action']=='preview' else 400)
        try: invitation = send_invitation(request.user,form,request.build_absolute_uri,signing_method=method)
        except ValidationError as error: return Response({'detail':error.messages[0]},status=400)
        except Exception: return Response({'detail':'Invitation Not Sent. Your Details Are Still Here. Retry When Connected.'},status=503)
        return Response({'invitation_id':invitation.pk,'status':'Awaiting Instructor Signature','signing_method':method})
