"""Print the existing immutable training snapshots alongside logbook entries."""
import base64
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils.dateparse import parse_datetime
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, Paragraph, Table, TableStyle

from endorsement.models import Endorsement
from endorsement.participants import received
from endorsement.rendering import render_signature


def signed_lessons(user, flights):
    records = received(user, Endorsement.objects.all()).filter(
        kind='LES', flight_id__in=[flight.pk for flight in flights],
        invalidation__isnull=True, replacement__isnull=True,
    ).select_related('flight').order_by('completed_date', 'pk')
    return {record.flight_id: record for record in records}


def standalone_endorsements(user):
    return received(user, Endorsement.objects.all()).exclude(kind__in=['LES', 'GND']).select_related(
        'invalidation', 'replacement').order_by('completed_date', 'pk')


def signed_record_content(record, width, scale=1, *, compact=False, inline_lesson=False, signature_near_credentials=False):
    """Retain signed wording and hash; compensate for the outer table's scaling."""
    from endorsement.catalog import short_label, signer_date_applies
    from endorsement.solo_rescission import status
    from logbook.date_formats import display_date

    payload = record.signed_data  # Decrypts and verifies the immutable snapshot.
    data = payload['document']
    style = ParagraphStyle('PrintedSignedRecord', fontName='Helvetica', fontSize=(6.5 if compact else 8.5) / scale,
                           leading=(7.5 if compact else 10.5) / scale, spaceAfter=(.5 if compact else 3) / scale)
    small = ParagraphStyle('PrintedSignatureAudit', parent=style,
                           fontSize=(6 if compact else 7.5) / scale, leading=(7 if compact else 9) / scale)

    def paragraph(text, selected_style=style):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), selected_style)

    contextual_lesson = inline_lesson and record.kind == 'LES'
    title = 'Lesson Details' if record.kind == 'LES' else short_label(record.kind)
    state = status(record)
    if state != 'signed':
        title += ' - ' + {'expired': 'EXPIRED', 'rescinded': 'VOID', 'invalidated': 'INVALID', 'previous': 'PREVIOUS VERSION'}.get(state, state.upper())
    content = [] if contextual_lesson and state == 'signed' else [Paragraph('<b>' + escape(title) + '</b>', style)]
    from endorsement.training_snapshot import signed_flight_details
    if not contextual_lesson:
        content.extend(paragraph(line, small) for line in signed_flight_details(payload, include_remarks=False))
    # This is a presentation of fields in the verified signed snapshot, never a
    # rewrite of the stored body. Historical records without detail_1 keep it all.
    lesson_details = (data.get('details', {}).get('detail_1') or data.get('detail_1')) if contextual_lesson else None
    content.append(paragraph(lesson_details if lesson_details else payload['body']))
    credential = data.get('instructor_name', '')
    if data.get('instructor_certificate'):
        credential += ' | Certificate / Authorization ' + data['instructor_certificate']
    if data.get('instructor_end_date') and (contextual_lesson or signer_date_applies(data)):
        date_type = data.get('instructor_date_type', '')
        date_label = {'RE': 'Recent Experience Through', 'Exp.': 'Certificate Expires'}.get(date_type, date_type) if contextual_lesson else date_type
        credential += ' | ' + date_label + ' ' + display_date(data['instructor_end_date'])
    signature = render_signature(payload['strokes'], payload['aspect_ratio'])
    signature_width = (46 if compact else 66) / scale
    signature_slot = (56 if compact else 90) / scale
    image = Image(BytesIO(base64.b64decode(signature.split(',', 1)[1])),
                  width=signature_width, height=signature_width / payload['aspect_ratio'])
    image.hAlign = 'LEFT'
    credential_label = ('' if contextual_lesson else 'Instructor: ') + credential
    credential_width = width - signature_slot
    if signature_near_credentials:
        from reportlab.pdfbase.pdfmetrics import stringWidth
        credential_width = min(credential_width, stringWidth(credential_label, small.fontName, small.fontSize) + 8 / scale)
    signature_row = Table([[paragraph(credential_label, small), image]],
                          colWidths=[credential_width, signature_slot], hAlign='LEFT')
    signature_row.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                                       ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                       ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                                       ('TOPPADDING', (0, 0), (-1, -1), (.5 if compact else 1) / scale),
                                       ('BOTTOMPADDING', (0, 0), (-1, -1), (.5 if compact else 1) / scale)]))
    content.append(signature_row)
    signed = parse_datetime(payload['signed_at'])
    signed_label = 'Signed Electronically ' + signed.strftime('%b %d, %Y %H:%M %Z')
    if compact:
        content.append(paragraph(signed_label, small))
        hash_style = ParagraphStyle('CompactSignatureHash', parent=small, fontSize=5 / scale, leading=6 / scale)
        content.append(paragraph('SHA-256: ' + record.fingerprint, hash_style))
    else:
        content.append(paragraph(signed_label + ' | Signature Hash: ' + record.fingerprint, small))
    return content


def display_table(header, rows, lessons, indices, widths, table_style, scale):
    """One data row per flight; a signed lesson adds one spanning detail row."""
    data = [header]
    spans = []
    gaps = []
    groups = []
    for index in indices:
        start = len(data)
        data.append(rows[index])
        if index in lessons:
            row_index = len(data)
            # Extra padding is inside the spanning cell, never a hidden column.
            content = signed_record_content(lessons[index], sum(widths) - 40 / scale, scale, compact=True, inline_lesson=True, signature_near_credentials=True)
            data.append([content] + [''] * (len(header) - 1))
            spans.extend([('SPAN', (0, row_index), (-1, row_index)),
                          ('ALIGN', (0, row_index), (-1, row_index), 'LEFT'),
                          ('LEFTPADDING', (0, row_index), (-1, row_index), 20 / scale),
                          ('RIGHTPADDING', (0, row_index), (-1, row_index), 20 / scale),
                          ('TOPPADDING', (0, row_index), (-1, row_index), 2 / scale),
                          ('BOTTOMPADDING', (0, row_index), (-1, row_index), 2 / scale),
                          ('BACKGROUND', (0, row_index), (-1, row_index), colors.HexColor('#f7f7f7'))])
            gap = len(data)
            data.append([''] * len(header))
            gaps.append(gap)
            spans.extend([('SPAN', (0, gap), (-1, gap)),
                          ('BACKGROUND', (0, gap), (-1, gap), colors.white),
                          ('LINEBELOW', (0, gap), (-1, gap), 0, colors.white),
                          ('TOPPADDING', (0, gap), (-1, gap), 0),
                          ('BOTTOMPADDING', (0, gap), (-1, gap), 0)])
        groups.append((start, len(data)))
    heights = [3 / scale if index in gaps else None for index in range(len(data))]
    table = Table(data, colWidths=widths, rowHeights=heights, repeatRows=1, hAlign='LEFT')
    table.setStyle(table_style)
    table.setStyle(TableStyle(spans))
    return table, groups


def partition_sessions(records):
    """Partition the already-selected sample, so addenda cannot bypass its cap."""
    return ([record for record in records if not record.simulator],
            [record for record in records if record.simulator])


def simulator_addendum(records, width, *, lessons=None, include_remarks=True):
    """Device hours stay separate from aircraft hours, with repeating headings."""
    from decimal import Decimal
    from reportlab.platypus import LongTable
    from logbook.date_formats import display_date
    style = ParagraphStyle('SimulatorAddendum', fontName='Helvetica', fontSize=8.5, leading=10)

    def cell(value):
        return Paragraph(escape(str(value or '—')).replace('\n', '<br/>'), style)

    records = list(records)
    lessons = lessons or {}
    spans, groups = [], []
    rows = [['Date', 'Aircraft Type', 'Device / ID', 'Program', 'Duration', 'Sim Instrument', 'Approaches', 'Holding']]
    for record in records:
        start = len(rows)
        from flights.approach_locations import approach_label
        approaches = '\n'.join(f'{approach_label(item)} × {item.number}'
                               for item in record.approach_set.all())
        holding = record.hold or any(item.hold for item in record.holding_set.all())
        rows.append([cell(display_date(record.date)),
                     cell(record.aircraft_type), cell(' '.join(filter(None, [record.device_type, record.atd_type, record.device_id])) or record.registration),
                     cell(record.training_program), f'{record.duration:.1f}',
                     f'{record.simulated_instrument or 0:.1f}', cell(approaches), 'Yes' if holding else '—'])
        details = flight_record_details(record, simulator=True, include_remarks=include_remarks)
        content = [cell(line) for line in details]
        lesson = lessons.get(getattr(record, 'pk', None))
        if lesson:
            content.extend(signed_record_content(lesson, width - 24))
        if content:
            index = len(rows)
            rows.append([content] + [''] * 7)
            spans.extend([('SPAN', (0, index), (-1, index)),
                          ('ALIGN', (0, index), (-1, index), 'LEFT'),
                          ('LEFTPADDING', (0, index), (-1, index), 12),
                          ('RIGHTPADDING', (0, index), (-1, index), 12),
                          ('BACKGROUND', (0, index), (-1, index), colors.HexColor('#f7f7f7'))])
        groups.append((start, len(rows)-1))

    total = sum((Decimal(str(record.duration)) for record in records), Decimal('0'))
    instrument = sum((Decimal(str(record.simulated_instrument or 0)) for record in records), Decimal('0'))
    rows.append(['Simulator Totals', '', '', '', f'{total:.1f}', f'{instrument:.1f}', '', ''])
    fractions = [.16, .12, .20, .08, .09, .10, .18, .07]
    table = LongTable(rows, colWidths=[width * value for value in fractions], repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5),
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8),
        ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 8.5),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LINEBELOW', (0, 0), (-1, 0), .8, colors.black),
        ('LINEBELOW', (0, 1), (-1, -1), .25, colors.lightgrey),
        ('BACKGROUND', (0, -1), (-1, -1), colors.whitesmoke),
        ('ALIGN', (4, 1), (5, -1), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    if groups:
        start, end = groups[-1]
        groups[-1] = (start, end + 1)  # Keep the final session and total together.
    table.setStyle(TableStyle(spans + [('NOSPLIT', (0, start), (-1, end)) for start, end in groups]))
    return table


def aircraft_type_cell(aircraft, style, cumulative_hours=None):
    from flights.aircraft_classification import summary_key
    category = getattr(aircraft, 'aircraft_category', '')
    aircraft_class = getattr(aircraft, 'aircraft_class', '')
    classification = summary_key(category, aircraft_class)
    text = escape(str(aircraft))
    if classification:
        hours = f' {cumulative_hours:.1f}' if cumulative_hours is not None else ''
        text += f'<br/><font size="6.5" color="#64748b">{escape(classification)}{hours}</font>'
    return Paragraph(text, style)


def ground_training_records(user):
    """Print current signed training received; omit superseded versions from totals."""
    return received(user, Endorsement.objects.filter(kind='GND',
        invalidation__isnull=True, replacement__isnull=True)).select_related(
            'invalidation', 'replacement').order_by('completed_date', 'pk')


def ground_training_addendum(records, width):
    from decimal import Decimal
    from reportlab.platypus import KeepTogether, Spacer, HRFlowable
    records = list(records)
    content = []
    total = Decimal('0')
    for index, record in enumerate(records):
        # Duration and wording both come from the verified signed snapshot.
        total += Decimal(record.signed_data['document']['details']['detail_2'])
        block = signed_record_content(record, width)
        if index == len(records) - 1:
            block.extend([Spacer(1, 8), Paragraph(f'<b>Ground Training Total: {total:.1f} hr</b>',
                ParagraphStyle('GroundTrainingTotal', fontName='Helvetica', fontSize=8.5, leading=11))])
        content.append(KeepTogether(block))
        if index < len(records) - 1:
            content.append(HRFlowable(width='100%', thickness=.5, color=colors.lightgrey,
                                      spaceBefore=8, spaceAfter=8))
    return content


def flight_record_details(record, *, simulator=False, include_remarks=True):
    lines = []
    remarks = getattr(record, 'remarks', '')
    if include_remarks and remarks:
        lines.append('Remarks: ' + str(remarks))
    full_stops = getattr(record, 'night_full_stop_count', None)
    if full_stops is not None and not simulator:
        lines.append(f'Night Full Stops: {full_stops}')
    if getattr(record, 'intercepting_tracking', False):
        lines.append('Intercepting / Tracking: Yes')
    if simulator and hasattr(record, 'remarks'):
        if getattr(record, 'route', ''):
            lines.append('Recorded Route: ' + str(record.route))
        lines.append('Training Location: Not Recorded Separately' + ('; See Remarks.' if include_remarks else '.'))
    if any(not getattr(item, 'airport', '') for item in record.approach_set.all()):
        lines.append('Approach Locations: Not Recorded Separately' + ('; See Remarks.' if include_remarks else '.'))
    return lines


def flight_route_cell(record, style, *, include_remarks=True):
    text = escape(str(record.route or ''))
    details = flight_record_details(record, include_remarks=include_remarks)
    if details:
        text += '<br/><font size="7.5" color="#475569">' + '<br/>'.join(
            escape(line).replace('\n', '<br/>') for line in details) + '</font>'
    return Paragraph(text, style)


def approach_cell(approaches, style):
    """Print airport/type/count in two columns when four or more types are logged."""
    entries = []
    for item in approaches:
        parts = [getattr(item, 'airport', ''), item.approach_type or 'Unspecified']
        if getattr(item, 'runway', ''):
            parts.append('RWY ' + item.runway)
        count = item.number if item.number is not None else '?'
        entries.append(Paragraph(escape(' '.join(filter(None, parts)) + f' × {count}'), style))
    if not entries:
        return ''
    if len(entries) < 4:
        return Paragraph('<br/>'.join(item.text for item in entries), style)
    rows = [entries[index:index+2] for index in range(0, len(entries), 2)]
    if len(rows[-1]) == 1:
        rows[-1].append('')
    table = Table(rows, colWidths=[44, 44], hAlign='LEFT')
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return table
