"""Facing-page logbook tables: each left/right pair has identical flight rows."""
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import ActionFlowable, PageBreak, Paragraph, Table, TableStyle

from flights.aircraft_classification import summary_key
from logbook.date_formats import display_date

ZERO = Decimal('0')
DEFAULT_CATEGORIES = ('ASEL', 'AMEL', 'ASES', 'AMES', 'HELO', 'GYRO', 'GL', 'PL', 'BALLOON', 'AIRSHIP')
CATEGORY_LABELS = {key: key for key in DEFAULT_CATEGORIES}
CATEGORY_LABELS.update(OTHER='OTHER')

STYLE = ParagraphStyle('TraditionalLogbook', fontName='Helvetica', fontSize=7, leading=8.5)
HEADER = ParagraphStyle('TraditionalHeader', parent=STYLE, alignment=1, fontSize=6, leading=7)


class AlignTraditionalSpread(ActionFlowable):
    """For duplex printing, a left-hand page has an even physical page number."""
    def apply(self, doc):
        if doc.page % 2:
            doc.canv._d2l_traditional_page_side = 'separator'
            doc.handle_pageBreak()


class TraditionalPageTable(Table):
    """Identify the rendered spread side independently of cover/addendum pages."""
    def draw(self):
        self.canv._d2l_traditional_page_side = self.traditional_side
        super().draw()
        from .marker_rendering import record_table_markers
        record_table_markers(self, self.canv)


def number(value):
    return Decimal(str(value or 0))


def hours(value):
    return str(value.quantize(Decimal('.1'), rounding=ROUND_HALF_UP)) if value else ''


def paragraph(text, style=STYLE):
    return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)


def route_cell(route, width=104):
    lines, line = [], ''
    for code in (route or '').split('-'):
        candidate = line + code
        if line and stringWidth(candidate, STYLE.fontName, STYLE.fontSize) > width:
            lines.append(line)
            line = code + '-'
        else:
            line = candidate + '-'
    if line:
        lines.append(line[:-1])
    return paragraph('\n'.join(lines))


def classification(flight):
    aircraft = flight.aircraft_type
    return summary_key(aircraft.aircraft_category, aircraft.aircraft_class) or 'OTHER'


def split_content(content, width, height=240):
    """Continue long remarks/signoffs on aligned rows without clipping any text."""
    remaining = list(content)
    chunks, chunk, used = [], [], 0
    while remaining:
        flow = remaining.pop(0)
        _, needed = flow.wrap(width, height)
        if needed <= height - used:
            chunk.append(flow)
            used += needed
            continue
        if chunk:
            chunks.append(chunk)
            chunk, used = [], 0
            remaining.insert(0, flow)
            continue
        pieces = flow.split(width, height)
        if not pieces:
            raise ValueError('A training detail cannot fit in the traditional logbook column.')
        chunk.append(pieces[0])
        chunks.append(chunk)
        chunk, used = [], 0
        remaining = pieces[1:] + remaining
    if chunk or not chunks:
        chunks.append(chunk)
    return chunks


def flight_rows(flights, categories, remarks_width, *, lessons, include_remarks, marker_navigation=None):
    from flights.approach_locations import approach_label
    from .training_rows import signed_record_content
    rows = []
    for flight in flights:
        duration = number(flight.duration)
        left_numbers = [duration] + [duration if classification(flight) == category else ZERO for category in categories]
        left_numbers += [number(flight.landings_day), number(flight.landings_night)]
        left = [paragraph(display_date(flight.date)), paragraph(str(flight.aircraft_type)),
                paragraph(str(flight.registration or '')), route_cell(flight.route)]
        left += [hours(value) for value in left_numbers[:-2]] + [str(int(value)) if value else '' for value in left_numbers[-2:]]
        approaches = list(flight.approach_set.all())
        right_numbers = [number(flight.night), number(flight.instrument), number(flight.simulated_instrument),
                         sum((number(item.number) for item in approaches), ZERO)]
        right_numbers += [duration if getattr(flight, role) else ZERO for role in
                          ('cross_country', 'solo', 'pilot_in_command', 'second_in_command', 'dual', 'instructor')]
        right = [hours(value) for value in right_numbers[:3]]
        right += [str(int(right_numbers[3])) if right_numbers[3] else '',
                  paragraph('\n'.join(f'{item.number} x {approach_label(item)}' for item in approaches))]
        right += [hours(value) for value in right_numbers[4:]]
        notes = []
        if include_remarks and flight.remarks:
            notes.append(paragraph(flight.remarks))
        if flight.hold or any(item.hold for item in flight.holding_set.all()):
            notes.append(paragraph('Holding'))
        if flight.intercepting_tracking:
            notes.append(paragraph('Intercepting and Tracking'))
        if flight.pk in lessons:
            notes.extend(signed_record_content(lessons[flight.pk], remarks_width - 8, compact=True, inline_lesson=True))
        for index, part in enumerate(split_content(notes, remarks_width - 8)):
            rows.append((left if index == 0 else [paragraph('Continued')] + [''] * (len(left)-1),
                         (right if index == 0 else [''] * len(right)) + [part],
                         left_numbers if index == 0 else [ZERO] * len(left_numbers),
                         right_numbers if index == 0 else [ZERO] * len(right_numbers),
                         flight.pk if index == 0 else None))
    return rows


def make_table(data, widths, heights=None, *, side, category_count=0):
    table = TraditionalPageTable(data, colWidths=widths, rowHeights=heights, hAlign='LEFT')
    table.traditional_side = side
    spans = [('SPAN', (0, 0), (2, 0)), ('SPAN', (3, 0), (3, 1)),
             ('SPAN', (5, 0), (4+category_count, 0)), ('SPAN', (-2, 0), (-1, 0))] if side == 'left' else [
             ('SPAN', (0, 0), (4, 0)), ('SPAN', (5, 0), (10, 0))]
    table.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#777777')),
        ('BOX', (0, 0), (-1, -1), .7, colors.HexColor('#333333')),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#ffffff')),
        ('BACKGROUND', (0, 0), (-1, 1), colors.HexColor('#eeeeee')),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'), ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        *spans,
        *([('BACKGROUND', (5 + offset, 1), (5 + offset, -1), colors.HexColor('#eeeeee'))
           for offset in range(0, category_count, 2)] if side == 'left' else
          [('BACKGROUND', (column, 1), (column, -1), colors.HexColor('#eeeeee'))
           for column in range(0, len(widths) - 1, 2) if column not in (3, 4)]),
    ]))
    return table


def traditional_logbook(flights, width, height, *, lessons=None, include_remarks=True, opening_balances=(), marker_navigation=None):
    """Return left/right spreads, including matching page and carried totals."""
    flights = list(flights)
    if not flights:
        return []
    categories = list(DEFAULT_CATEGORIES)
    for item in [*flights, *opening_balances]:
        key = classification(item)
        if key not in categories:
            categories.append(key)
    left_widths = [42, 44, 48, 110, 42] + [(width - 334) / len(categories)] * len(categories) + [24, 24]
    right_widths = [35, 35, 35, 24, 76, 35, 35, 35, 35, 35, 35]
    right_widths.append(width - sum(right_widths))
    left_header = [paragraph('Year / Aircraft', HEADER), '', '', paragraph('Route of Flight', HEADER), paragraph('Total', HEADER),
                   paragraph('Aircraft Category and Class', HEADER)] + [''] * (len(categories)-1) + [paragraph('Landings', HEADER), '']
    left_labels = [paragraph(text, HEADER) for text in ['Date', 'Aircraft Make and Model', 'Aircraft Ident', '', 'Duration',
                    *[CATEGORY_LABELS[key] for key in categories], 'Day', 'Night']]
    right_header = [paragraph('Conditions of Flight', HEADER)] + [''] * 4 + [paragraph('Type of Piloting Time', HEADER)] + [''] * 5 + [paragraph('Remarks and Endorsements', HEADER)]
    right_labels = [paragraph(text, HEADER) for text in ['Night', 'Actual Instrument', 'Simulated Instrument (Hood)',
                    'App No.', 'Approach Type / Location', 'Cross Country', 'Solo', 'Pilot in Command',
                    'Second in Command', 'Dual Received', 'As Flight Instructor', '']]
    left_totals = [ZERO] * (len(categories)+3)
    right_totals = [ZERO] * 10
    for item in opening_balances:
        value = number(item.total_time)
        left_totals[0] += value
        left_totals[1+categories.index(classification(item))] += value
        for index, field in enumerate(('night', 'instrument', 'simulated_instrument')):
            right_totals[index] += number(getattr(item, field, 0))
        for index, field in enumerate(('cross_country', 'solo', 'pilot_in_command', 'second_in_command', 'dual', 'instructor'), 4):
            right_totals[index] += number(getattr(item, field, 0))
    rows = flight_rows(flights, categories, right_widths[-1], lessons=lessons or {}, include_remarks=include_remarks, marker_navigation=marker_navigation)
    # Both table headers use the taller height, so rows share identical baselines.
    headers = []
    for data, widths, side in (([left_header,left_labels],left_widths,'left'),([right_header,right_labels],right_widths,'right')):
        table = make_table(data,widths,side=side,category_count=len(categories))
        table.wrap(width,height)
        headers.append(table._rowHeights)
    header_heights = [max(a,b) for a,b in zip(*headers)]
    footer_heights = [20,20,20]
    available = height - sum(header_heights) - sum(footer_heights) - 20
    groups, group, used = [], [], 0
    for row in rows:
        row_height = 23
        for data, widths in ((row[0],left_widths),(row[1],right_widths)):
            table = Table([data],colWidths=widths)
            table.setStyle(TableStyle([('FONTSIZE',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
            table.wrap(width,height)
            row_height = max(row_height,table._rowHeights[0])
        if row_height > available:
            raise ValueError('A logbook row is too tall for the selected paper size.')
        if group and (used+row_height > available or len(group) >= 14):
            groups.append(group);group=[];used=0
        group.append((row,row_height));used+=row_height
    if group:
        groups.append(group)
    story=[]
    for group in groups:
        page_left=[sum((row[2][index] for row,_ in group),ZERO) for index in range(len(left_totals))]
        page_right=[sum((row[3][index] for row,_ in group),ZERO) for index in range(len(right_totals))]
        forwarded_left,forwarded_right=left_totals[:],right_totals[:]
        left_totals=[a+b for a,b in zip(left_totals,page_left)]
        right_totals=[a+b for a,b in zip(right_totals,page_right)]
        for side,widths,head,labels,values,forwarded,total in (
            ('left',left_widths,left_header,left_labels,page_left,forwarded_left,left_totals),
            ('right',right_widths,right_header,right_labels,page_right,forwarded_right,right_totals)):
            data=[head,labels]+[row[0 if side=='left' else 1] for row,_ in group]
            heights=header_heights+[row_height for _,row_height in group]
            # Blank rows keep short exports shaped like a physical logbook.
            blanks=max(0,min(14-len(group),int((available-sum(heights[2:]))//23)))
            data += [['']*len(widths) for _ in range(blanks)]
            heights += [23]*blanks
            for title,amounts in [('Totals This Page',values),('Amount Forwarded',forwarded),('Totals to Date',total)]:
                if side=='left':
                    cells=[paragraph(title)]+['']*3+[hours(value) for value in amounts[:-2]]+[str(int(value)) if value else '' for value in amounts[-2:]]
                else:
                    cells=[hours(value) for value in amounts[:3]]+[str(int(amounts[3])) if amounts[3] else '', '']+[hours(value) for value in amounts[4:]]+[paragraph(title)]
                data.append(cells)
            heights+=footer_heights
            if story:story.append(PageBreak())
            table=make_table(data,widths,heights,side=side,category_count=len(categories))
            if side == 'right' and marker_navigation:
                table.marker_navigation = marker_navigation
                table.marker_rows = [(index + 2, row[4]) for index, (row, _) in enumerate(group) if row[4] is not None]
            if side=='left':
                table.setStyle(TableStyle([('SPAN',(0,index),(3,index)) for index in range(len(data)-3,len(data))]))
            story.append(table)
    return story
