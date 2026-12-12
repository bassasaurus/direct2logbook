"""Temporary Admin deletion requires an explicit testing switch and a superuser."""
import uuid
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone
from endorsement.encryption import encrypt_payload
from endorsement.endorsements import digest
from endorsement.models import EndorsementInvitationDelivery, Endorsement, EndorsementDelivery, EndorsementInvalidation, EndorsementInvitation, EndorsementTestingSettings, InstructorTestResult, InstructorTestResultEvent, GroundTrainingRecord, TrainingNotification
from endorsement.tasks import deliver_endorsement


@override_settings(SECURE_SSL_REDIRECT=False,
                   SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class EndorsementAdminDeletionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('endorsement-admin', 'admin@example.com', 'password')
        self.client.force_login(self.user)
        self.toggle=EndorsementTestingSettings.objects.create(allow_endorsement_deletion=True)

    def endorsement(self,kind='BFR'):
        payload = {'body':'Synthetic test endorsement.', 'document':{'kind':kind,'details':{'detail_2':'1.5'}}}
        return Endorsement.objects.create(user=self.user,kind=kind,completed_date=timezone.now().date(),
            submission_id=uuid.uuid4(),encrypted_data=encrypt_payload({'endorsement':payload},self.user.pk),
            fingerprint=digest(payload),request_fingerprint='0'*64)

    def test_enabled_superuser_sees_confirmation_and_deletes_related_records(self):
        item=self.endorsement()
        result=InstructorTestResult.objects.create(endorsement=item,outcome='passed',test_date=item.completed_date)
        InstructorTestResultEvent.objects.create(record=result,outcome='passed',test_date=item.completed_date)
        EndorsementDelivery.objects.create(endorsement=item,recipient='pilot')
        EndorsementInvalidation.objects.create(endorsement=item,actor_id=self.user.pk,reason='Test record')
        EndorsementInvitation.objects.create(user=self.user,endorsement=item,submission_id=uuid.uuid4(),
            token_digest='a'*64,encrypted_data='',expires_at=timezone.now(),consumed_at=timezone.now())
        from profile.models import Reminder
        reminder=Reminder.objects.create(user=self.user,kind=Reminder.Kind.FLIGHT_REVIEW,
            last_qualifying_date=item.completed_date,completion_type=Reminder.CompletionType.FLIGHT_REVIEW)
        change=reverse('admin:signature_endorsement_change',args=[item.pk])
        delete=reverse('admin:signature_endorsement_delete',args=[item.pk])
        self.assertContains(self.client.get(change),delete)
        confirmation=self.client.get(delete)
        self.assertEqual(confirmation.status_code,200)
        self.assertContains(confirmation,'Are you sure')
        self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())
        self.assertEqual(self.client.post(delete,{'post':'yes'}).status_code,302)
        self.assertFalse(Endorsement.objects.exists())
        self.assertFalse(EndorsementDelivery.objects.exists())
        self.assertFalse(InstructorTestResult.objects.exists())
        self.assertFalse(InstructorTestResultEvent.objects.exists())
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertIsNone(EndorsementInvitation.objects.get().endorsement_id)
        self.assertFalse(Reminder.objects.filter(pk=reminder.pk).exists())

    def test_bulk_deletion_requires_confirmation_and_removes_selected_only(self):
        first=self.endorsement();second=self.endorsement();keep=self.endorsement()
        for item in (first,second,keep):
            result=InstructorTestResult.objects.create(endorsement=item)
            InstructorTestResultEvent.objects.create(record=result,outcome='pending')
        url=reverse('admin:signature_endorsement_changelist')
        data={'action':'delete_selected','_selected_action':[first.pk,second.pk]}
        self.assertContains(self.client.post(url,data),'Are you sure')
        self.assertEqual(Endorsement.objects.count(),3)
        self.assertEqual(self.client.post(url,{**data,'post':'yes'}).status_code,302)
        self.assertEqual(list(Endorsement.objects.values_list('pk',flat=True)),[keep.pk])
        self.assertEqual(list(InstructorTestResult.objects.values_list('endorsement_id',flat=True)),[keep.pk])
        self.assertEqual(InstructorTestResultEvent.objects.count(),1)

    def test_disabling_switch_blocks_individual_and_bulk_deletion(self):
        self.toggle.allow_endorsement_deletion=False
        self.toggle.save()
        item=self.endorsement()
        url=reverse('admin:signature_endorsement_delete',args=[item.pk])
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,403)
        request=RequestFactory().get('/admin/');request.user=self.user
        self.assertEqual(admin.site._registry[Endorsement].get_actions(request),{})
        self.client.post(reverse('admin:signature_endorsement_changelist'),
            {'action':'delete_selected','_selected_action':[item.pk],'post':'yes'})
        self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())

    def test_staff_with_model_delete_permission_cannot_use_testing_exception(self):
        item=self.endorsement()
        staff=get_user_model().objects.create_user('endorsement-staff',is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(content_type__app_label='signature',
            codename__in=['view_endorsement','delete_endorsement']))
        self.client.force_login(staff)
        self.assertEqual(self.client.post(reverse('admin:signature_endorsement_delete',args=[item.pk]),{'post':'yes'}).status_code,403)
        self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())

    def test_enabled_deletion_does_not_enable_editing_or_independent_audit_deletion(self):
        item=self.endorsement()
        self.assertEqual(self.client.post(reverse('admin:signature_endorsement_change',args=[item.pk]),{'kind':'IPC'}).status_code,403)
        request=RequestFactory().get('/admin/');request.user=self.user
        for model in (EndorsementDelivery,EndorsementInvalidation,InstructorTestResult,InstructorTestResultEvent):
            self.assertFalse(admin.site._registry[model].has_delete_permission(request))
        item.refresh_from_db();self.assertEqual(item.kind,'BFR')

    def ground_lesson(self):
        record=self.endorsement('GND')
        return GroundTrainingRecord.objects.create(endorsement=record,duration='1.5')

    def invitation(self,kind='LES'):
        return EndorsementInvitation.objects.create(user=self.user,submission_id=uuid.uuid4(),
            token_digest=uuid.uuid4().hex*2,expires_at=timezone.now(),
            encrypted_data=encrypt_payload({'invitation':{'kind':kind}},self.user.pk))

    def test_signed_flight_and_ground_lessons_delete_with_their_dependents(self):
        for kind in ('LES','GND'):
            with self.subTest(kind=kind):
                record=self.endorsement(kind)
                if kind=='GND':
                    GroundTrainingRecord.objects.create(endorsement=record,duration='1.5')
                notice=TrainingNotification.objects.create(endorsement=record,event='signed')
                url=reverse('admin:signature_endorsement_delete',args=[record.pk])
                confirmation=self.client.get(url)
                self.assertContains(confirmation,'Are you sure')
                self.assertNotContains(confirmation,'your account doesn’t have permission')
                self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,302)
                self.assertFalse(Endorsement.objects.filter(pk=record.pk).exists())
                self.assertFalse(TrainingNotification.objects.filter(pk=notice.pk).exists())
                self.assertFalse(GroundTrainingRecord.objects.filter(endorsement_id=record.pk).exists())

    def test_ground_admin_deletes_the_signed_record_together_and_bulk_keeps_unselected(self):
        ground=self.ground_lesson();keep=self.ground_lesson()
        url=reverse('admin:signature_groundtrainingrecord_delete',args=[ground.pk])
        self.assertContains(self.client.get(url),'Are you sure')
        self.assertTrue(Endorsement.objects.filter(pk=ground.pk).exists())
        self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,302)
        self.assertFalse(Endorsement.objects.filter(pk=ground.pk).exists())
        other=self.ground_lesson()
        url=reverse('admin:signature_groundtrainingrecord_changelist')
        data={'action':'delete_selected','_selected_action':[other.pk]}
        self.assertContains(self.client.post(url,data),'Are you sure')
        self.assertEqual(self.client.post(url,{**data,'post':'yes'}).status_code,302)
        self.assertTrue(Endorsement.objects.filter(pk=keep.pk).exists())
        self.assertFalse(Endorsement.objects.filter(pk=other.pk).exists())

    def test_pending_requests_for_each_training_kind_can_be_deleted_without_signed_records(self):
        keep=self.endorsement()
        for kind in ('LES','GND','BFR'):
            with self.subTest(kind=kind):
                invitation=self.invitation(kind)
                notice=TrainingNotification.objects.create(invitation=invitation,event='initiated')
                delivery=EndorsementInvitationDelivery.objects.create(invitation=invitation,
                    token_digest='b'*64,encrypted_data='private encrypted email',expires_at=timezone.now())
                url=reverse('admin:signature_endorsementinvitation_delete',args=[invitation.pk])
                self.assertContains(self.client.get(url),'Are you sure')
                self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,302)
                self.assertFalse(EndorsementInvitation.objects.filter(pk=invitation.pk).exists())
                self.assertFalse(TrainingNotification.objects.filter(pk=notice.pk).exists())
                self.assertFalse(EndorsementInvitationDelivery.objects.filter(pk=delivery.pk).exists())
        self.assertTrue(Endorsement.objects.filter(pk=keep.pk).exists())

    def test_invitation_delivery_admin_is_read_only_and_hides_private_email(self):
        delivery=EndorsementInvitationDelivery.objects.create(invitation=self.invitation(),
            token_digest='b'*64,encrypted_data='private encrypted email',expires_at=timezone.now())
        change=reverse('admin:signature_endorsementinvitationdelivery_change',args=[delivery.pk])
        response=self.client.get(change)
        self.assertEqual(response.status_code,200)
        self.assertNotContains(response,'private encrypted email')
        self.assertNotContains(response,'b'*64)
        self.assertEqual(self.client.post(change,{'failed':False}).status_code,403)
        self.assertEqual(self.client.post(reverse('admin:signature_endorsementinvitationdelivery_delete',
            args=[delivery.pk]),{'post':'yes'}).status_code,403)

    def test_deleting_a_consumed_invitation_keeps_its_signed_record(self):
        record=self.endorsement();invitation=self.invitation()
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(endorsement=record,consumed_at=timezone.now())
        url=reverse('admin:signature_endorsementinvitation_delete',args=[invitation.pk])
        self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,302)
        self.assertFalse(EndorsementInvitation.objects.filter(pk=invitation.pk).exists())
        self.assertTrue(Endorsement.objects.filter(pk=record.pk).exists())

    def test_all_training_delete_entry_points_require_toggle_and_superuser(self):
        record=self.endorsement('LES');ground=self.ground_lesson();invitation=self.invitation()
        records=[record,ground,invitation]
        staff=get_user_model().objects.create_user('training-delete-staff',is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(content_type__app_label='signature'))
        for actor,enabled in ((self.user,False),(staff,True)):
            self.toggle.allow_endorsement_deletion=enabled;self.toggle.save()
            self.client.force_login(actor)
            for obj in records:
                with self.subTest(model=obj._meta.model_name,enabled=enabled,actor=actor.pk):
                    url=reverse('admin:signature_'+obj._meta.model_name+'_delete',args=[obj.pk])
                    self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,403)
                    request=RequestFactory().get('/admin/');request.user=actor
                    self.assertEqual(admin.site._registry[type(obj)].get_actions(request),{})
                    self.assertTrue(type(obj).objects.filter(pk=obj.pk).exists())

    def test_queued_delivery_for_deleted_test_record_is_a_no_op(self):
        item=self.endorsement();pk=item.pk;item.delete()
        with patch('endorsement.tasks.EmailMessage') as message:
            self.assertIsNone(deliver_endorsement.run(pk))
        message.assert_not_called()

    def test_admin_toggle_saves_immediately_and_records_who_changed_it(self):
        url=reverse('admin:signature_endorsementtestingsettings_change',args=[1])
        self.assertContains(self.client.get(url),'Allow Endorsement Deletion')
        request=RequestFactory().get('/admin/');request.user=self.user
        view=admin.site._registry[Endorsement]
        self.assertTrue(view.has_delete_permission(request))
        self.assertEqual(self.client.post(url,{'_save':'Save'}).status_code,302)
        self.assertFalse(view.has_delete_permission(request))
        self.toggle.refresh_from_db()
        self.assertFalse(self.toggle.allow_endorsement_deletion)
        self.assertEqual(self.toggle.updated_by,self.user)
        self.assertEqual(self.client.post(url,{'allow_endorsement_deletion':'on','_save':'Save'}).status_code,302)
        self.assertTrue(view.has_delete_permission(request))
        from django.contrib.admin.models import LogEntry, CHANGE
        self.assertEqual(LogEntry.objects.filter(content_type__app_label='signature',
            content_type__model='endorsementtestingsettings',action_flag=CHANGE).count(),2)

    def test_toggle_is_off_when_unconfigured_and_admin_creates_one_default_record(self):
        EndorsementTestingSettings.objects.all().delete()
        request=RequestFactory().get('/admin/');request.user=self.user
        self.assertFalse(admin.site._registry[Endorsement].has_delete_permission(request))
        url=reverse('admin:signature_endorsementtestingsettings_changelist')
        for _ in range(2):
            self.assertEqual(self.client.get(url,follow=True).status_code,200)
        self.assertEqual(EndorsementTestingSettings.objects.count(),1)
        self.assertFalse(EndorsementTestingSettings.objects.get().allow_endorsement_deletion)

    def test_staff_cannot_view_or_change_toggle_even_with_model_permissions(self):
        staff=get_user_model().objects.create_user('toggle-staff',is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(content_type__app_label='signature',
            content_type__model='endorsementtestingsettings'))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('admin:signature_endorsementtestingsettings_changelist')).status_code,403)
        url=reverse('admin:signature_endorsementtestingsettings_change',args=[1])
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertEqual(self.client.post(url,{'_save':'Save'}).status_code,403)
        self.toggle.refresh_from_db();self.assertTrue(self.toggle.allow_endorsement_deletion)

    def test_switching_off_after_confirmation_blocks_the_pending_delete(self):
        item=self.endorsement()
        url=reverse('admin:signature_endorsement_delete',args=[item.pk])
        self.assertEqual(self.client.get(url).status_code,200)
        EndorsementTestingSettings.objects.filter(pk=1).update(allow_endorsement_deletion=False)
        self.assertEqual(self.client.post(url,{'post':'yes'}).status_code,403)
        self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())
