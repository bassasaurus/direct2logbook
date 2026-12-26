"""Vertical margin callouts and PDF navigation, without changing flight row heights."""
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable, Table, TableStyle, Paragraph


MARKER_MARGIN = 1.2 * inch


class MarkerNavigation:
    def __init__(self, entries):
        self.entries = [dict(item, ordinal=index, page=None)
                        for index, item in enumerate((item for item in entries if item['included']), 1)]
        self.by_flight, self.pages = {}, {}
        for item in self.entries:
            self.by_flight.setdefault(item['flight_id'], []).append(item)

    def record(self, flight_id, canvas, y):
        for item in self.by_flight.get(flight_id, ()):
            if item['page'] is not None:
                continue
            page = canvas.getPageNumber()
            _, target = canvas.absolutePosition(0, y)
            item['page'] = page
            key = 'logbook-marker-' + str(item['ordinal'])
            canvas.bookmarkPage(key, fit='XYZ', left=0, top=target + 10, zoom=0)
            canvas.addOutlineEntry(item['label'], key, level=0)
            self.pages.setdefault(page, []).append((item, target))

    def draw_page(self, canvas, doc):
        entries = self.pages.get(canvas.getPageNumber(), ())
        if not entries:
            return
        grouped = {}
        for item, target in entries:
            group = grouped.setdefault(item['flight_id'], [dict(item), target, [], []])
            group[2].append(item['label'])
            group[3].append(item['ordinal'])
        entries = [(dict(item, label=' / '.join(labels), ordinals=numbers), target)
                   for item, target, labels, numbers in grouped.values()]
        width, height = doc.pagesize
        low, high = 90, height - 40
        # Pack vertical labels into parallel lanes. Every box must cover its
        # target row so a triangle can attach directly without a leader line.
        placements = None
        lanes = max(1, int((doc.rightMargin - 14) // 22))
        for font_size in (8.5, 8, 7, 6, 5, 4, 3, 2, 1):
            occupied, candidate = [[] for _ in range(lanes)], []
            for item, target in entries:
                label_length = stringWidth(item['label'], 'Helvetica-Bold', font_size) + 10
                badge_space = 12 * len(item['ordinals'])
                length = label_length + badge_space
                choices = []
                for lane, intervals in enumerate(occupied):
                    start = low
                    for bottom, top in sorted(intervals) + [(high, high)]:
                        if bottom - start >= length:
                            earliest = max(start, target - badge_space - label_length + 4)
                            latest = min(bottom - length, target - badge_space - 4)
                            if earliest <= latest:
                                position = max(earliest, min(target - badge_space - label_length / 2, latest))
                                choices.append((abs(position + badge_space + label_length / 2 - target), lane, position))
                        start = top + 4
                if not choices:
                    break
                _, lane, bottom = min(choices)
                occupied[lane].append((bottom, bottom + length))
                candidate.append((item, target, lane, bottom + badge_space, label_length, font_size))
            else:
                placements = candidate
                break
        if placements is None:
            raise ValueError('Too many long marker labels on one page. Select fewer markers or shorter labels.')
        canvas.saveState()
        canvas.resetTransforms()
        edge = width - doc.rightMargin - 6
        for item, target, lane, bottom, length, size in placements:
            x, center = edge + 12 + lane * 22, bottom + length / 2
            canvas.setStrokeColor(colors.HexColor('#555555'))
            canvas.setFillColor(colors.HexColor('#f3f3f3'))
            canvas.setLineWidth(.7)
            canvas.roundRect(x, bottom, 12, length, 1, stroke=1, fill=1)
            # Keep index references outside the vertical label, upright and readable.
            for index, ordinal in enumerate(item['ordinals']):
                circle_y = bottom - 7 - index * 12
                canvas.setFillColor(colors.white)
                canvas.circle(x + 6, circle_y, 5, stroke=1, fill=1)
                canvas.setFillColor(colors.black)
                badge_size = min(6.5, 8 / stringWidth(str(ordinal), 'Helvetica-Bold', 1))
                canvas.setFont('Helvetica-Bold', badge_size)
                canvas.drawCentredString(x + 6, circle_y - badge_size * .32, str(ordinal))
            # A filled triangle shares the box edge and points at the exact row.
            # Slightly overlap the border to avoid a visible seam at its base.
            triangle = canvas.beginPath()
            triangle.moveTo(x + .5, target + 4)
            triangle.lineTo(x - 6.5, target)
            triangle.lineTo(x + .5, target - 4)
            triangle.close()
            canvas.setFillColor(colors.black)
            canvas.drawPath(triangle, stroke=0, fill=1)
            canvas.saveState()
            canvas.translate(x + 6, center); canvas.rotate(90)
            canvas.setFillColor(colors.black); canvas.setFont('Helvetica-Bold', size)
            canvas.drawCentredString(0, -size * .32, item['label'])
            canvas.restoreState()
        canvas.restoreState()


def record_table_markers(table, canvas):
    navigation = getattr(table, 'marker_navigation', None)
    if navigation:
        for row_index, flight_id in table.marker_rows:
            navigation.record(flight_id, canvas, (table._rowpositions[row_index] + table._rowpositions[row_index + 1]) / 2)


class MarkerIndex(Flowable):
    def __init__(self, navigation):
        super().__init__()
        self.navigation = navigation
        self.table = None

    def wrap(self, width, height):
        if self.table is None:
            style = getSampleStyleSheet()['Normal']
            rows = [[Paragraph('<b>No.</b>', style), Paragraph('<b>Logbook Marker</b>', style), Paragraph('<b>Page</b>', style)]]
            for item in self.navigation.entries:
                key = 'logbook-marker-' + str(item['ordinal'])
                label = escape(item['label'])
                text = f'<link href="#{key}">{label}</link><br/>{escape(item["date"])} · {escape(item["route"])}'
                rows.append([str(item['ordinal']), Paragraph(text, style), str(item['page'] or '—')])
            self.table = Table(rows, colWidths=[35, width - 80, 45], repeatRows=1)
            self.table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                ('LINEBELOW',(0,0),(-1,0),.5,colors.grey),('BOTTOMPADDING',(0,0),(-1,-1),7),
                ('TOPPADDING',(0,0),(-1,-1),7)]))
        return self.table.wrap(width, height)

    def split(self, width, height):
        self.wrap(width, height)
        return self.table.split(width, height)

    def draw(self):
        self.table.drawOn(self.canv, 0, 0)
