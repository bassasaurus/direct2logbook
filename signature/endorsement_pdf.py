"""Printable copies of the immutable signed snapshot."""
import base64
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, HRFlowable
from signature.rendering import render_signature
from signature.endorsements import RESPONSIBILITY
from logbook.date_formats import display_date


def endorsement_pdf(endorsement):
    payload = endorsement.signed_data
    data = payload['document']
    from .catalog import short_label, presentation, signer_date_applies
    title = short_label(data['kind'])
    output = BytesIO()
    styles = getSampleStyleSheet()
    document = SimpleDocTemplate(output, pagesize=(612, 792), leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54,
                                 pageCompression=0, title=title, author='Direct2Logbook')
    story = []
    def paragraph(text, style='BodyText'):
        story.append(Paragraph(escape(text), styles[style]))
        story.append(Spacer(1, 10))
    paragraph(title, 'Title')
    if getattr(endorsement, 'is_sample', False):
        paragraph('SAMPLE - NOT A VALID ENDORSEMENT', 'Heading2')
    from .models import Endorsement
    invalidation = getattr(endorsement, 'invalidation', None)
    if invalidation:
        paragraph('INVALIDATED - ' + invalidation.reason, 'Heading2')
        paragraph(f'Marked invalid by record owner {display_date(invalidation.created_at.date())}. Original signed wording retained.', 'Normal')
    replacement = Endorsement.objects.filter(supersedes_id=endorsement.pk).values_list('pk', flat=True).first() if endorsement.pk else None
    if replacement:
        paragraph(f'REPLACED by Endorsement {replacement}. Original signed wording retained.', 'Heading2')
    if getattr(endorsement, 'supersedes_id', None):
        paragraph(f'Correction of Endorsement {endorsement.supersedes_id}. Original retained.', 'Normal')
    paragraph(payload['body'])
    if data.get('authorization_endorsement_date') or data.get('authorization_training_date'):
        paragraph('Authorization Until ' + display_date(data['authorization_expires']))
    paragraph(f"{presentation(data['kind'])['signer_section_label']}: {data['instructor_name']}" + (f" | Certificate / Authorization {data['instructor_certificate']}" if data.get('instructor_certificate') else ''))
    if data.get('instructor_end_date') and signer_date_applies(data):
        paragraph(f"{data['instructor_date_type']} {display_date(data['instructor_end_date'])}")
    if data.get('details', {}).get('signer_organization'):
        paragraph(data['details']['signer_organization'])
    if data.get('details', {}).get('signer_position'):
        paragraph(data['details']['signer_position'])
    if data.get('details', {}).get('designation_expiration'):
        paragraph('Designation Expiration ' + display_date(data['details']['designation_expiration']))
    if data.get('details', {}).get('issuer_role'):
        from .catalog import ISSUERS
        paragraph(ISSUERS[data['details']['issuer_role']])
    signature = render_signature(payload['strokes'], payload['aspect_ratio'])
    image = BytesIO(base64.b64decode(signature.split(',', 1)[1]))
    width = min(3 * inch, 1.2 * inch * payload['aspect_ratio'])
    story.append(Image(image, width=width, height=width / payload['aspect_ratio'], hAlign='LEFT'))
    from django.utils.dateparse import parse_datetime
    from datetime import timezone as dt_timezone
    signed = parse_datetime(payload['signed_at']).astimezone(dt_timezone.utc)
    paragraph('Signed electronically ' + display_date(signed.date()) + signed.strftime(' %H:%M UTC'), 'Normal')
    story.append(Spacer(1, 16))
    story.append(HRFlowable(width='100%', color=colors.HexColor('#cbd5e1')))
    if endorsement.flight_index is not None:
        paragraph(f"Logbook index: Flight {payload.get('flight_reference') or endorsement.flight_index} (correlation only)", 'Normal')
    paragraph('Record fingerprint (SHA-256):', 'Normal')
    paragraph(' '.join(endorsement.fingerprint[i:i+16] for i in range(0, 64, 16)), 'Code')
    paragraph(RESPONSIBILITY, 'Normal')
    for index in data.get('supporting_records', {}):
        paragraph(f'Supporting logbook index: Flight {index} (correlation only)', 'Normal')
    paragraph('Wording based on ' + (data.get('reference') or ('FAA AC 61-65K A.69' if data['kind']=='BFR' else 'FAA AC 61-65K A.71')) + '. A fingerprint checks record integrity; it does not verify instructor identity or qualifications.', 'Normal')
    document.build(story)
    return output.getvalue()
