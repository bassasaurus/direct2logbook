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
    output = BytesIO()
    styles = getSampleStyleSheet()
    document = SimpleDocTemplate(output, pagesize=(612, 792), leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54,
                                 pageCompression=0, title='Flight Review' if data['kind'] == 'BFR' else 'Instrument Proficiency Check', author='Direct2Logbook')
    story = []
    def paragraph(text, style='BodyText'):
        story.append(Paragraph(escape(text), styles[style]))
        story.append(Spacer(1, 10))
    paragraph('Flight Review (BFR)' if data['kind'] == 'BFR' else 'Instrument Proficiency Check (IPC)', 'Title')
    if getattr(endorsement, 'is_sample', False):
        paragraph('SAMPLE - NOT A VALID ENDORSEMENT', 'Heading2')
    paragraph(payload['body'])
    paragraph(f"Instructor: {data['instructor_name']} | CFI {data['instructor_certificate']}")
    paragraph(f"{data['instructor_date_type']} {display_date(data['instructor_end_date'])}")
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
    paragraph(f'Logbook reference: Flight {endorsement.flight_index} (correlation only)', 'Normal')
    paragraph('Record fingerprint (SHA-256):', 'Normal')
    paragraph(' '.join(endorsement.fingerprint[i:i+16] for i in range(0, 64, 16)), 'Code')
    paragraph(RESPONSIBILITY, 'Normal')
    paragraph('Wording based on FAA AC 61-65K, A.69 / A.71. A fingerprint checks record integrity; it does not verify instructor identity.', 'Normal')
    document.build(story)
    return output.getvalue()
