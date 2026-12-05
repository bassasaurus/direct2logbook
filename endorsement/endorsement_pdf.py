"""Printable copies of the immutable signed snapshot."""
import base64
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, HRFlowable
from endorsement.rendering import render_signature
from endorsement.endorsements import RESPONSIBILITY
from logbook.date_formats import display_date
from django.utils import timezone
from datetime import date


class EndorsementDocument(SimpleDocTemplate):
    """Draw the status after page content, without changing the signed payload."""
    watermark = None

    def afterPage(self):
        if self.watermark:
            canvas = self.canv
            width, height = self.pagesize
            canvas.saveState()
            canvas.translate(width / 2, height / 2)
            canvas.rotate(45)
            canvas.setFillColor(colors.HexColor('#d01818'))
            canvas.setFillAlpha(.28)
            font_size = {'EXPIRED': 62, 'INVALID': 62}.get(self.watermark, 86)
            canvas.setFont('Helvetica-Bold', font_size)
            canvas.drawCentredString(0, -font_size * .34, self.watermark)
            canvas.restoreState()
        super().afterPage()



def endorsement_pdf_filename(endorsement):
    from .record_names import record_title
    from .solo_rescission import status
    state = status(endorsement)
    event = getattr(endorsement, 'invalidation', None)
    label = 'Previous Version' if state == 'previous' else 'VOID' if state == 'rescinded' else 'Invalidated' if event else 'EXPIRED' if state == 'expired' else 'Signed'
    return record_title(endorsement.signed_data['document'], label, flight_number=endorsement.flight_number) + '.pdf'


def endorsement_pdf(endorsement):
    payload = endorsement.signed_data
    data = payload['document']
    from .catalog import short_label, presentation, signer_date_applies
    from .record_names import training_record_title
    title = training_record_title(endorsement.flight_number) if endorsement.kind == 'LES' else short_label(data['kind'])
    output = BytesIO()
    styles = getSampleStyleSheet()
    for name in ('BodyText','Normal'):
        styles[name].fontSize = 8
        styles[name].leading = 9.5
    styles['Title'].fontSize = 11
    styles['Title'].leading = 13
    styles['Heading2'].fontSize = 8.5
    styles['Heading2'].leading = 10
    styles['Code'].fontSize = 7
    styles['Code'].leading = 9
    styles['Code'].leftIndent = 0
    styles['Code'].rightIndent = 0
    for name in ('BodyText','Normal','Code','Heading2','Title'):
        styles[name].spaceBefore = 0
        styles[name].spaceAfter = 0
    document = EndorsementDocument(output, pagesize=(396, 306), leftMargin=18, rightMargin=18, topMargin=14, bottomMargin=14,
                                 pageCompression=0, title=title, author='Direct2Logbook')
    expires = date.fromisoformat(data['authorization_expires']) if data.get('authorization_expires') else None
    from .expiry import is_expired, signing_zone
    expired = is_expired(payload)
    invalidation = getattr(endorsement, 'invalidation', None)
    document.watermark = None if endorsement.kind in ('LES', 'GND') else 'VOID' if invalidation and invalidation.source == 'instructor_void' else 'INVALID' if invalidation else 'EXPIRED' if expired else None
    story = []
    def paragraph(text, style='BodyText'):
        story.append(Paragraph(escape(text), styles[style]))
        story.append(Spacer(1, 2))
    paragraph(title, 'Title')
    story.append(HRFlowable(width='100%', color=colors.HexColor('#cbd5e1'), thickness=.5))
    story.append(Spacer(1, 6))
    if getattr(endorsement, 'is_sample', False):
        paragraph('SAMPLE - NOT A VALID ENDORSEMENT', 'Heading2')
    from .models import Endorsement
    if endorsement.kind in ('LES', 'GND') and invalidation:
        paragraph('Previous Version - Original signed lesson preserved.', 'Normal')
    elif invalidation:
        paragraph(('VOID - Rescinded by Instructor: ' if invalidation.source=='instructor_void' else 'INVALIDATED - ') + invalidation.reason, 'Heading2')
        paragraph(f'Marked invalid {display_date(invalidation.created_at.date())}. Original signed wording retained.', 'Normal')
    replacement = Endorsement.objects.filter(supersedes_id=endorsement.pk).values_list('pk', flat=True).first() if endorsement.pk else None
    if replacement:
        paragraph('Replaced by Ground Training.' if endorsement.kind == 'GND' else f'Replaced by {endorsement.replacement.display_title}.' if endorsement.kind == 'LES' else f'REPLACED by Endorsement {replacement}. Original signed wording retained.', 'Heading2')
    if getattr(endorsement, 'supersedes_id', None):
        paragraph('Replaces Ground Training.' if endorsement.kind == 'GND' else f'Replaces {endorsement.supersedes.display_title}.' if endorsement.kind == 'LES' else f'Correction of Endorsement {endorsement.supersedes_id}. Original retained.', 'Normal')
    if data['kind'] in ('LES', 'GND'):
        story.append(Spacer(1, 4))
        story.append(HRFlowable(width='100%', color=colors.HexColor('#cbd5e1')))
        story.append(Spacer(1, 6))
        # Layout only: keep the immutable signed wording and its digest intact.
        from .training_snapshot import signed_flight_details
        for line in signed_flight_details(payload):
            paragraph(line, 'Normal')
        introduction, separator, details = payload['body'].partition(' Lesson details:')
        paragraph(introduction)
        if separator:
            story.append(Spacer(1, 4))
            paragraph('Lesson details:' + details)
        story.append(Spacer(1, 4))
    else:
        paragraph(payload['body'])
    if expires:
        paragraph(('Authorization Expired ' if expired else 'Authorization Until ') + display_date(expires) + ' | Midnight (' + signing_zone(payload) + ')')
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
    width = min(2 * inch, .8 * inch * payload['aspect_ratio'])
    story.append(Image(image, width=width, height=width / payload['aspect_ratio'], hAlign='LEFT'))
    from django.utils.dateparse import parse_datetime
    from datetime import timezone as dt_timezone
    signed = parse_datetime(payload['signed_at']).astimezone(dt_timezone.utc)
    paragraph('Signed electronically ' + display_date(signed.date()) + signed.strftime(' %H:%M UTC'), 'Normal')
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width='100%', color=colors.HexColor('#cbd5e1')))
    if endorsement.flight_index is not None and endorsement.kind != 'LES':
        paragraph(f"Index {endorsement.flight_number or payload.get('flight_reference') or endorsement.flight_index} (correlation only)", 'Normal')
    paragraph('SHA-256: ' + endorsement.fingerprint, 'Code')
    for index in data.get('supporting_records', {}):
        paragraph(f'Supporting logbook index: Flight {index} (correlation only)', 'Normal')
    if data['kind'] not in ('LES', 'GND'):
        paragraph('Wording: ' + (data.get('reference') or ('FAA AC 61-65K A.69' if data['kind']=='BFR' else 'FAA AC 61-65K A.71')) + '. Retain this signed record; verify your records before use.', 'Normal')
    document.build(story)
    return output.getvalue()
