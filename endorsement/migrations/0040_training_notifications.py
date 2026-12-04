from django.db import migrations,models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies=[('signature','0039_delivery_requested_copy')]
    operations=[migrations.CreateModel(name='TrainingNotification',fields=[
        ('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),
        ('event',models.CharField(max_length=12,choices=[('initiated','Initiated'),('signed','Signed')])),
        ('created_at',models.DateTimeField(auto_now_add=True)),('sent_at',models.DateTimeField(null=True,blank=True)),
        ('last_attempt',models.DateTimeField(null=True,blank=True)),('attempts',models.PositiveIntegerField(default=0)),('failed',models.BooleanField(default=False)),
        ('invitation',models.ForeignKey(to='signature.endorsementinvitation',on_delete=django.db.models.deletion.CASCADE,null=True,blank=True,related_name='student_notifications')),
        ('endorsement',models.ForeignKey(to='signature.endorsement',on_delete=django.db.models.deletion.CASCADE,null=True,blank=True,related_name='student_notifications')),
    ],options={'constraints':[
        models.CheckConstraint(condition=(models.Q(event='initiated',invitation__isnull=False,endorsement__isnull=True)|models.Q(event='signed',invitation__isnull=True,endorsement__isnull=False)),name='training_notice_source'),
        models.UniqueConstraint(fields=['invitation','event'],name='training_invitation_notice_unique'),models.UniqueConstraint(fields=['endorsement','event'],name='training_signed_notice_unique')]})]
