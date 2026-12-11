from logbook.date_formats import display_date
from decimal import ROUND_HALF_UP
from xml.sax.saxutils import escape
import logging
from flights.models import Flight, AllTotal, AircraftTotal, Regs, Power, Weight, AircraftAttributeTotal
from profile.models import Profile
from urllib.parse import urlparse, unquote
from decimal import Decimal
import datetime
from django.contrib.staticfiles import finders
from django.conf import settings
from django.core.files.storage import default_storage
from django.contrib.auth.models import User
from django.core.mail import EmailMessage
from django.utils import timezone
from django.db import OperationalError as DatabaseOperationalError
from django.db.models import F
from celery.exceptions import Retry, SoftTimeLimitExceeded
from botocore.exceptions import ClientError, ConnectionClosedError, EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError
from email.utils import make_msgid
import uuid
from .models import PDFRequest
from reportlab.lib.utils import ImageReader
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.platypus import (
    Paragraph,
    Flowable,
    Table,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
    PageBreak,
    Image as RLImage,
)
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import legal, letter, landscape
from io import BytesIO
from logbook.celery import app
import os
import boto3
import botocore
import sys
import platform
import inspect
import hashlib


class PageWidthTable(Flowable):
    """Scale a whole table to the frame width while retaining page splitting."""

    def __init__(self, table):
        super().__init__()
        self.table = table
        self.hAlign = 'LEFT'
        self.scale = 1.0

    def wrap(self, available_width, available_height):
        natural_width, natural_height = self.table.wrapOn(
            self.canv, available_width, available_height)
        self.scale = min(1.0, available_width / natural_width) if natural_width else 1.0
        self.width = natural_width * self.scale
        self.height = natural_height * self.scale
        return self.width, self.height

    def split(self, available_width, available_height):
        self.wrap(available_width, available_height)
        parts = self.table.splitOn(self.canv, available_width / self.scale,
                                   available_height / self.scale)
        return [PageWidthTable(part) for part in parts]

    def draw(self):
        self.canv.saveState()
        try:
            self.canv.scale(self.scale, self.scale)
            self.table.drawOn(self.canv, 0, 0)
        finally:
            self.canv.restoreState()


def _to_decimal_safe(val):
    try:
        return Decimal(str(val))
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        return Decimal("0.0")


logger = logging.getLogger(__name__)


def _func_fingerprint(func):
    try:
        src = inspect.getsource(func)
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        src = repr(func)
    h = hashlib.sha256(src.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return h


def _celery_env_report():
    from django.conf import settings as dj
    try:
        boto_ver = boto3.__version__
        botocore_ver = botocore.__version__
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        boto_ver = botocore_ver = "?"
    try:
        from django.core.files.storage import default_storage as ds
        storage_cls = f"{ds.__class__.__module__}.{ds.__class__.__name__}"
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        storage_cls = "<unknown>"
    return {
        "py": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE"),
        "AWS_BUCKET": getattr(dj, "AWS_STORAGE_BUCKET_NAME", None),
        "AWS_REGION": getattr(dj, "AWS_S3_REGION_NAME", None),
        "AWS_SIG": getattr(dj, "AWS_S3_SIGNATURE_VERSION", None),
        "DEBUG": getattr(dj, "DEBUG", None),
        "boto3": boto_ver,
        "botocore": botocore_ver,
        "storage": storage_cls,
    }


# --- helpers ---------------------------------------------------------------


def _entry(value, flight):
    """Render a cell value according to original logic."""
    if not value or value is False:
        return '-'
    if value is True:
        return str(flight.duration)
    return str(value)


# --- Numeric formatting helper ---


def _dec_str(val):
    """Convert a numeric field to a clean string with one decimal place using Decimal."""
    if val in (None, '', '-'):
        return '-'
    try:
        d = Decimal(str(val)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return str(d)
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        return str(val)


def _image_reader_from_storage(name: str):
    """Return a ReportLab ImageReader from a storage key (S3/local).

    Uses default_storage so it works under django-storages S3 as well as local FS.
    """
    with default_storage.open(name, "rb") as fh:
        return ImageReader(BytesIO(fh.read()))


def _static_image_reader(static_path: str):
    """Try to load an image from staticfiles, else return None."""
    abs_path = finders.find(static_path)
    if not abs_path:
        return None
    try:
        return ImageReader(abs_path)
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        return None


def _derive_storage_key_from_signature(sig):
    """Read a legacy storage key from the Profile signature, when applicable."""
    sig_name = getattr(getattr(sig, 'signature', None), 'name', None)
    if sig_name:
        return sig_name
    field = getattr(sig, 'rendered_signature', None)
    if isinstance(field, str) and field.startswith(('http://', 'https://')):
        parsed = urlparse(field)
        key = unquote(parsed.path.lstrip('/'))
        if key:
            return key
    return None


# --- main task -------------------------------------------------------------

def _build_pdf(user, *, sample=False, include_training=False, sections=None, layout='standard'):
    from .sections import DEFAULT_SECTIONS, validate_sections
    chosen_sections = set(validate_sections(sections)) if sections is not None else set(DEFAULT_SECTIONS)
    if layout not in ('standard', 'traditional'):
        raise ValueError('Choose a valid logbook format.')
    include_training = include_training or sections is not None or layout == 'traditional'
    user_pk = user.pk

    logger.info("pdf_generate: START user=%s env=%s fp=%s",
                user_pk, _celery_env_report(), _func_fingerprint(_build_pdf))

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=0.3 * inch,
        rightMargin=0.3 * inch,
        topMargin=0.5 * inch,
        bottomMargin=1.25 * inch,
    )
    styles = getSampleStyleSheet()

    story = []

    # try:
    #     if Profile.objects.filter(user=user).exists():
    #         sig = Profile.objects.get(user=user)
    #         raw = getattr(sig, 'signature', None)
    #         sig_key_dbg = _derive_storage_key_from_signature(sig)
    #         logger.info(
    #             "pdf_generate: signature raw=%r derived_key=%r", raw, sig_key_dbg)
    # except Exception as e:
    #     logger.warning("pdf_generate: signature precheck failed: %s", e)

    # cover page starts here
    def title_page(canvas, doc_):
        canvas.saveState()
        if sample:
            canvas.setFont('Helvetica-Bold', 7)
            canvas.drawString(24, doc_.pagesize[1] - 16, 'SAMPLE - AT MOST 50 FLIGHTS - TESTING ONLY')

        # Draw header wings image if available from static
        # wings = _static_image_reader('pdf_output/wings.png')
        # if wings is not None:
        #     canvas.drawImage(wings, 103, 205, width=800,
        #                      height=229, mask='auto')

        canvas.setFont('Helvetica-Oblique', 7)
        canvas.drawRightString(
            doc_.pagesize[0] - 30, 30, "Powered by Direct2Logbook.com")

        canvas.setFont('Helvetica', 10)
        page_number_text = f"{doc_.page}"
        canvas.drawRightString(doc_.pagesize[0] - 30, 18, page_number_text)
        canvas.restoreState()

    def add_later_page_number(canvas, doc_):
        canvas.saveState()
        if sample:
            canvas.setFont('Helvetica-Bold', 7)
            canvas.drawString(24, doc_.pagesize[1] - 16, 'SAMPLE - AT MOST 50 FLIGHTS - TESTING ONLY')

        canvas.setFont('Helvetica-Oblique', 7)
        canvas.drawRightString(
            doc_.pagesize[0] - 30,
            30,
            "Powered by Direct2Logbook.com"
        )

        if getattr(canvas, '_d2l_traditional_page_side', None) != 'right':
            # Hash the exact signature image bytes; this is not a PDF digital signature.
            signature_hash = None
            # Draw signature from storage if exists (use storage name, not URL)
            try:
                logger.debug("PDF sig: checking signature for user=%s", user.pk)
                if Profile.objects.filter(user=user).exists():
                    sig = Profile.objects.get(user=user)
                    raw = sig.rendered_signature
                    if raw and isinstance(raw, str) and raw.startswith('data:image'):
                        import base64
                        header, encoded = raw.split(',', 1)
                        img_bytes = base64.b64decode(encoded)
                        reader = ImageReader(BytesIO(img_bytes))
                        canvas.drawImage(reader, 240, 50, width=100,
                                         height=40, mask='auto')
                        signature_hash = hashlib.sha256(img_bytes).hexdigest()
                    else:
                        sig_key = _derive_storage_key_from_signature(sig)
                        if sig_key:
                            with default_storage.open(sig_key, 'rb') as fh:
                                img_bytes = fh.read()
                            reader = ImageReader(BytesIO(img_bytes))
                            canvas.drawImage(
                                reader, 240, 50, width=100, height=40, mask='auto')
                            signature_hash = hashlib.sha256(img_bytes).hexdigest()
            except SoftTimeLimitExceeded:
                raise
            except Exception as e:
                logger.warning("PDF sig: failed to embed signature: %s", e)
                # Non-fatal if signature cannot be loaded
                pass

            canvas.setFont('Helvetica', 10)
            canvas.drawString(
                30, 50, "I certify that the entries in this logbook are true.")

            canvas.setStrokeColorRGB(0, 0, 0)
            canvas.setLineWidth(0.5)
            canvas.line(240, 50, 480, 50)
            pilot_name = ' '.join(filter(None, [user.first_name, user.last_name]))
            canvas.setFont('Helvetica', 8)
            canvas.drawString(240, 39, pilot_name)
            if signature_hash:
                hash_label = 'Signature Hash (SHA-256): ' + signature_hash
                from reportlab.pdfbase.pdfmetrics import stringWidth
                hash_size = min(5.5, 240 * 5.5 / stringWidth(hash_label, 'Helvetica', 5.5))
                canvas.setFont('Helvetica', hash_size)
                canvas.drawString(240, 28, hash_label)

        canvas.setFont('Helvetica', 10)
        page_number_text = f"{doc_.page}"
        canvas.drawRightString(doc_.pagesize[0] - 30, 18, page_number_text)
        canvas.restoreState()

    spacer15 = Spacer(1, 1.5 * inch)
    spacer025 = Spacer(1, 0.25 * inch)

    story.append(spacer15)
    story.append(spacer025)
    text = f"<para size=50 leading=60 align=center>Logbook for {escape(user.first_name)} {escape(user.last_name)}</para>"
    title = Paragraph(text, style=styles["Normal"])
    story.append(title)
    story.append(spacer15)
    story.append(spacer15)

    text = f"<para size=15 align=center>Data current as of {display_date(datetime.date.today())}</para>"
    story.append(Paragraph(text, style=styles["Normal"]))
    story.append(PageBreak())

    cover_end = len(story)

    # summary page starts here
    spacer = Spacer(1, 0.25 * inch)
    text = "<para size=15 align=left><u><b>Category and Class Summary</b></u></para>"
    story.append(Paragraph(text, style=styles["Normal"]))
    story.append(spacer)

    # total table
    total_objects = AllTotal.objects.filter(user=user)
    totals_that_exist = [str(t.total)
                         for t in total_objects if t.total_time > 0.0]

    total_data = []
    for total in totals_that_exist:
        t = AllTotal.objects.filter(user=user).get(total=total)
        row = [
            str(t.total), str(t.total_time), str(t.pilot_in_command), str(
                t.second_in_command), str(t.cross_country),
            str(t.instructor), str(t.dual), str(t.solo), str(
                t.instrument), str(t.night), str(t.simulated_instrument),
            str(t.simulator), str(t.landings_day), str(
                t.landings_night), str(t.landings_day + t.landings_night),
            str(display_date(t.last_flown)
                ), str(t.last_30), str(t.last_60), str(t.last_90), str(t.last_180),
            str(t.last_yr), str(t.last_2yr), str(t.ytd),
        ]
        total_data.append(row)

    total_header = [
        "Cat/Class", "Time", "PIC", "SIC", "XC", "CFI", "Dual", "Solo",
        "IFR", "Night", "Hood", "Sim", "D Ldg", "N Ldg", "Total Ldg",
        "Last Flown", "30", "60", "90", "6mo", "1yr", "2yr", "Ytd",
    ]

    total_data.insert(0, total_header)
    total_table = Table(total_data, repeatRows=1, hAlign='LEFT')
    total_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
    ]))

    story.append(PageWidthTable(total_table))
    story.append(spacer)

    # role_table
    role_objects = Power.objects.filter(user=user)
    role_data = [[str(r.role), str(r.turbine), str(r.piston)]
                 for r in role_objects]
    role_header = ["Role", "Turbine", "Piston"]
    role_data.insert(0, role_header)
    role_table = Table(role_data, hAlign="LEFT")
    role_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
    ]))

    # regs_table
    regs_objects = Regs.objects.filter(user=user)
    regs_data = [[str(r.reg_type), str(r.pilot_in_command),
                  str(r.second_in_command)] for r in regs_objects]
    regs_header = ["FAR", "PIC", "SIC"]
    regs_data.insert(0, regs_header)
    regs_table = Table(regs_data, hAlign='LEFT')
    regs_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (0, 0), (-1, -1), 'RIGHT'),
    ]))

    # weight_table
    weight_objects = Weight.objects.filter(user=user)
    weights_that_exist = [w for w in weight_objects if w.total > 0.0]
    weight_data = [[str(w.weight), str(w.total)] for w in weights_that_exist]
    weight_header = ['Weight', 'Total']
    weight_data.insert(0, weight_header)
    weight_table = Table(weight_data, hAlign='LEFT')
    weight_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
    ]))

    # endorsement_table
    attribute_objects = AircraftAttributeTotal.objects.filter(user=user)
    endorsements_that_exist = [e for e in attribute_objects if e.total > 0.0 and e.attribute != 'Simple']
    endorsement_data = [[str(e.attribute), str(e.total)]
                        for e in endorsements_that_exist]
    attribute_header = ['Aircraft Attribute', 'Total']
    endorsement_data.insert(0, attribute_header)
    endorsement_table = Table(endorsement_data, hAlign='LEFT')
    endorsement_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
    ]))

    # misc_table
    story.append(Paragraph(
        "<para size=15 align=left><u><b>Misc Summary</b></u></para>", style=styles["Normal"]))
    story.append(spacer)
    misc_data = [[role_table, regs_table, weight_table, endorsement_table]]
    story.append(PageWidthTable(Table(misc_data, hAlign="LEFT")))
    story.append(spacer)

    # aircraft stats table
    story.append(Paragraph(
        "<para size=15 align=left><u><b>Aircraft Summary</b></u></para>", style=styles["Normal"]))
    story.append(spacer)

    stat_objects = AircraftTotal.objects.filter(user=user)
    stat_data = []
    for s in stat_objects:
        # Skip rows if any required date fields are None
        if None in [s.last_flown, s.last_30, s.last_60, s.last_90, s.last_180, s.last_yr, s.last_2yr, s.ytd]:
            continue
        row = [
            str(s.aircraft_type), str(s.total_time), str(s.pilot_in_command), str(
                s.second_in_command), str(s.cross_country),
            str(s.instructor), str(s.dual), str(s.solo), str(
                s.instrument), str(s.night), str(s.simulated_instrument),
            str(s.simulator), str(s.landings_day), str(s.landings_night),
            str(display_date(s.last_flown)
                ), str(s.last_30), str(s.last_60), str(s.last_90), str(s.last_180),
            str(s.last_yr), str(s.last_2yr), str(s.ytd),
        ]
        stat_data.append(row)

    stat_header = [
        "Type", "Time", "PIC", "SIC", "XC", "CFI", "Dual", "Solo",
        "IFR", "Night", "Hood", "Sim", "D Ldg", "N Ldg",
        "Last Flown", "30", "60", "90", "6mo", "1yr", "2yr", "Ytd",
    ]
    stat_data.insert(0, stat_header)

    stat_table = Table(stat_data, repeatRows=1, hAlign='LEFT')
    stat_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
        ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
        ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
    ]))

    story.append(PageWidthTable(stat_table))
    story.append(spacer)

    if include_training:
        if 'totals' not in chosen_sections:
            del story[cover_end:]
        if 'cover' not in chosen_sections:
            del story[:cover_end]

    # logbook section (page-level subtotals)
    # ---------------------------------------------------------------------
    # Start the logbook on a new page so we can accurately size per-page chunks.
    if story and not isinstance(story[-1], PageBreak):
        story.append(PageBreak())

    logbook_header = [
        'Date', 'Type', 'Reg', 'Route', 'Block', 'PIC', 'SIC', 'XC', 'Night',
        'IFR', 'Appr', 'Hold', 'D Ldg', 'N Ldg', 'Hood', 'CFI', 'Dual', 'Solo', 'Sim'
    ]

    if sample:
        flight_objects = Flight.objects.filter(user=user).order_by('date', 'pk')[:50]
    elif settings.DEBUG:
        flight_objects = Flight.objects.filter(
            user=user).order_by('-date', '-pk')[:100]
    else:
        flight_objects = Flight.objects.filter(user=user).order_by('date', 'pk')

    if include_training:
        if not chosen_sections.intersection(('flights', 'simulators')):
            flight_objects = flight_objects.none()
        if layout == 'standard':
            from flights.cumulative_hours import with_cumulative_category_hours
            flight_objects = with_cumulative_category_hours(flight_objects)
        flight_objects = list(flight_objects.select_related('aircraft_type', 'registration').prefetch_related('approach_set', 'holding_set'))
        flight_objects.sort(key=lambda flight: (flight.date, flight.pk))
        from .training_rows import signed_lessons, partition_sessions
        lesson_records = signed_lessons(user, flight_objects) if 'lessons' in chosen_sections else {}
        flight_objects, simulator_sessions = partition_sessions(flight_objects)
        if 'flights' not in chosen_sections:
            flight_objects = []
        if not flight_objects and story and isinstance(story[-1], PageBreak):
            story.pop()
        logbook_header = logbook_header[:-1]
        lesson_rows = {index: lesson_records[flight.pk] for index, flight in enumerate(flight_objects) if flight.pk in lesson_records}
    else:
        lesson_rows = {}

    if layout == 'traditional':
        from .traditional import AlignTraditionalSpread, traditional_logbook
        from flights.models import Imported
        opening_balances = list(Imported.objects.filter(user=user).select_related('aircraft_type'))
        logbook_spreads = traditional_logbook(flight_objects, doc.width - 12, doc.height - 12,
            lessons=lesson_records, include_remarks='remarks' in chosen_sections,
            opening_balances=opening_balances)
        if logbook_spreads:
            story.append(AlignTraditionalSpread())
            story.extend(logbook_spreads)
    else:
        approach_style = styles['Normal'].clone('LogbookApproaches')
        approach_style.fontSize = 10
        approach_style.leading = 12
        if include_training:
            approach_style.fontSize = 8.5
            approach_style.leading = 10

        # Build raw rows with Decimals for numeric fields.
        logbook_rows = []
        for f in flight_objects:
            date_str = display_date(f.date)
            from flights.approach_locations import approach_label
            approach_lines = [escape(f'{approach_label(approach)} × {approach.number}')
                              for approach in f.approach_set.all()]
            appr = Paragraph('<br/>'.join(approach_lines), approach_style) if approach_lines else ''
            if include_training:
                from .training_rows import approach_cell
                appr = approach_cell(list(f.approach_set.all()), approach_style)
            hold = 'Yes' if getattr(f, 'hold', False) or any(h.hold for h in f.holding_set.all()) else '-'

            def dec_or_zero(val):
                # For numeric fields: if not null/empty, wrap in Decimal(str(val)), else Decimal("0.0")
                if val not in (None, '', '-'):
                    try:
                        return Decimal(str(val))
                    except SoftTimeLimitExceeded:
                        raise
                    except Exception:
                        return Decimal("0.0")
                return Decimal("0.0")
            # Ensure PIC, SIC, XC, Night, IFR, CFI, Dual, Solo go through dec_or_zero
            row = [
                date_str,
                str(f.aircraft_type),
                str(f.device_id or f.registration or '') if getattr(f, 'simulator', False) else str(f.registration),
                str(f.route),
                dec_or_zero(f.duration) if not f.simulator else Decimal('0.0'), # Aircraft block time
                dec_or_zero(f.duration) if getattr(f, "pilot_in_command", False) and not f.simulator else Decimal(
                    "0.0"),   # PIC time = duration if logged as PIC
                dec_or_zero(f.duration) if getattr(f, "second_in_command", False) and not f.simulator else Decimal(
                    "0.0"),  # SIC time = duration if logged as SIC
                dec_or_zero(f.duration) if getattr(f, "cross_country", False) and not f.simulator else Decimal(
                    "0.0"),  # XC time = duration if logged as XC
                dec_or_zero(f.night) if not f.simulator else Decimal("0.0"),              # Night
                dec_or_zero(f.instrument) if not f.simulator else Decimal("0.0"),         # IFR
                appr,
                hold,
                dec_or_zero(f.landings_day) if not f.simulator else Decimal("0.0"),
                dec_or_zero(f.landings_night) if not f.simulator else Decimal("0.0"),
                dec_or_zero(f.simulated_instrument) if not f.simulator else Decimal("0.0"),
                dec_or_zero(f.duration) if getattr(f, "instructor", False) and not f.simulator else Decimal(
                    "0.0"),  # CFI time = duration if logged as CFI
                dec_or_zero(f.duration) if getattr(f, "dual", False) and not f.simulator else Decimal(
                    "0.0"),        # Dual time = duration if logged as Dual
                dec_or_zero(f.duration) if getattr(f, "solo", False) and not f.simulator else Decimal(
                    "0.0"),  # Solo time = duration if logged as Solo
                dec_or_zero(f.duration) if f.simulator else Decimal("0.0"),
            ]
            logbook_rows.append(row[:-1] if include_training else row)

        # Now, build display rows for logbook (convert Decimals to pretty strings)
        from decimal import ROUND_HALF_UP

        def display_cell(val, colidx):
            # Numeric columns: 4,5,6,7,8,9,12,13,14,15,16,17,18
            # Landings columns (12, 13) as integer, others as 1 decimal
            if colidx in [4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 17, 18]:
                if colidx in (12, 13):
                    # Landings: int, show 0 if 0
                    try:
                        return str(int(val)) if val is not None else '0'
                    except SoftTimeLimitExceeded:
                        raise
                    except Exception:
                        return '0'
                else:
                    # Other numerics: 1 decimal place
                    try:
                        return str(val.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
                    except SoftTimeLimitExceeded:
                        raise
                    except Exception:
                        return '0.0'
            else:
                # Non-numeric fields: leave as is
                return val

        logbook_display_rows = []
        for row_index, row in enumerate(logbook_rows):
            disp_row = [display_cell(row[i], i) for i in range(len(row))]
            if include_training:
                from .training_rows import aircraft_type_cell, flight_route_cell
                disp_row[1] = aircraft_type_cell(flight_objects[row_index].aircraft_type, approach_style, getattr(flight_objects[row_index], 'cumulative_category_hours', None))
                disp_row[3] = flight_route_cell(flight_objects[row_index], approach_style, include_remarks='remarks' in chosen_sections)
                for column in (2,):
                    disp_row[column] = Paragraph(escape(disp_row[column]), approach_style)
            logbook_display_rows.append(disp_row)
        # Map each display row to its corresponding raw row index (since 1:1)
        display_row_map = list(range(len(logbook_rows)))

        # Fix the approach column so additional entries grow the row, not the page width.
        numeric_cols = [4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 17]
        if not include_training:
            numeric_cols.append(18)
        all_data = [logbook_header] + logbook_display_rows
        total_width_row = [''] * len(logbook_header)
        for col in numeric_cols:
            total_width_row[col] = display_cell(sum((row[col] for row in logbook_rows), Decimal('0')), col)
        natural_widths = [None] * len(logbook_header)
        natural_widths[0] = 90
        natural_widths[10] = 100
        # Running totals can have more digits than an individual flight.
        proto_table = Table(all_data + [total_width_row], colWidths=natural_widths, repeatRows=1, hAlign='LEFT')
        proto_style = TableStyle([
            ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10),
            ('LINEBELOW', (0, 0), (-1, 0), 1.0, colors.black),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
            ('LINEBELOW', (0, 0), (-1, -1), .25, colors.black),
            ('ALIGN', (4, 0), (-1, -1), 'RIGHT'),
            ('ALIGN', (10, 0), (10, -1), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('RIGHTPADDING', (0, 0), (0, -1), 10),
            ('LEFTPADDING', (1, 0), (1, -1), 8),
            ('RIGHTPADDING', (2, 0), (2, -1), 10),
            ('LEFTPADDING', (3, 0), (3, -1), 8),
            ('RIGHTPADDING', (3, 0), (3, -1), 10),
            # Add padding to numeric columns to prevent overlap for large numbers
            ('RIGHTPADDING', (4, 0), (-1, -1), 8),
            ('LEFTPADDING', (4, 0), (-1, -1), 6),
        ])
        proto_table.setStyle(proto_style)
        proto_table.wrapOn(None, doc.width, doc.height)
        col_widths = getattr(proto_table, '_colWidths', None)
        # Slightly increase widths for Block, PIC, SIC, and XC columns
        if col_widths:
            for idx in [4, 5, 6, 7]:  # Block, PIC, SIC, XC
                col_widths[idx] += 10

            # Keep natural widths: PageWidthTable scales text, padding and columns
            # together. Shrinking columns alone makes dates overlap aircraft types.

        if include_training:
            # Reserve real print space rather than scaling a very wide table's text
            # down to fit. Long routes and approach lists grow vertically.
            from reportlab.pdfbase.pdfmetrics import stringWidth
            col_widths = [70, 70, 50, 124, 28, 24, 24, 24, 28, 24, 94, 24, 26, 26, 26, 24, 24, 24]
            for column in numeric_cols:
                col_widths[column] = max(col_widths[column], stringWidth(total_width_row[column], 'Helvetica', 8.5) + 4)
            proto_style = TableStyle([
                ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5),
                ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 7.5),
                ('LINEBELOW', (0, 0), (-1, 0), .8, colors.black),
                ('LINEBELOW', (0, 1), (-1, -1), .25, colors.lightgrey),
                ('ALIGN', (4, 0), (-1, -1), 'RIGHT'),
                ('ALIGN', (10, 0), (10, -1), 'LEFT'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 2),
                ('RIGHTPADDING', (0, 0), (-1, -1), 2),
                ('TOPPADDING', (0, 0), (-1, -1), 2),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ])

        header_para = Paragraph(
            "<para size=15 align=left><u><b>Logbook</b></u></para>", style=styles["Normal"])
        _, header_h = header_para.wrap(doc.width, doc.height)
        first_spacer_h = 0.25 * inch

        # SimpleDocTemplate's default frame has six-point insets on every side.
        frame_width, frame_height = doc.width - 12, doc.height - 12
        scale = min(1.0, frame_width / sum(col_widths))
        if include_training:
            from .training_rows import display_table
            measured_table, row_groups = display_table(logbook_header, logbook_display_rows, lesson_rows,
                range(len(logbook_rows)), col_widths, proto_style, scale)
        else:
            measured_table = Table(all_data, colWidths=col_widths)
            measured_table.setStyle(proto_style)
        measured_table.wrapOn(None, frame_width, frame_height)
        header_height = measured_table._rowHeights[0]
        row_heights = ([sum(measured_table._rowHeights[start:end]) for start, end in row_groups]
                       if include_training else measured_table._rowHeights[1:])

        # Totals are data rows, so do not inherit the table header's smaller font.
        footer_style = TableStyle(proto_style.getCommands() + [
            ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5 if include_training else 10),
        ])

        # Reserve the actual footer height, including the amount-forwarded row on
        # subsequent pages. Keep each flight and its totals on the same page.
        sample_footer = Table(
            [['' for _ in logbook_header]] * 3,
            colWidths=col_widths, hAlign='LEFT'
        )
        sample_footer.setStyle(footer_style)
        _, reserved_footer_h = sample_footer.wrap(doc.width, doc.height)
        footer_row_height = reserved_footer_h / 3
        footer_gap = 0.1 * inch

        page_chunks = []
        page_row_indices = []
        n_rows = len(logbook_display_rows)
        page_start = 0
        while page_start < n_rows:
            first_page = not page_chunks
            reserved = (2 if first_page else 3) * footer_row_height * scale + footer_gap
            if first_page:
                reserved += header_h + first_spacer_h
            available = frame_height - reserved - header_height * scale
            page_end, used_height = page_start, 0
            while page_end < n_rows and used_height + row_heights[page_end] * scale <= available:
                used_height += row_heights[page_end] * scale
                page_end += 1
            if page_end == page_start:
                raise ValueError('A flight and its approach or lesson details are too tall to fit on one PDF page.')
            rows_this_page = list(range(page_start, page_end))
            table_data = [logbook_header] + [logbook_display_rows[idx]
                                             for idx in rows_this_page]
            if include_training:
                page_table, _ = display_table(logbook_header, logbook_display_rows, lesson_rows,
                    rows_this_page, col_widths, proto_style, scale)
            else:
                page_table = Table(table_data, colWidths=col_widths,
                                   repeatRows=1, hAlign='LEFT')
                page_table.setStyle(proto_style)
            page_chunks.append(page_table)
            page_row_indices.append([display_row_map[idx]
                                    for idx in rows_this_page])
            page_start = page_end

        # Second pass: render each page, append only the logbook table for each page
        num_pages = len(page_chunks)
        # --- Initialize cumulative totals for running total ---
        cumulative_vals = {col: Decimal("0.0") for col in numeric_cols}
        for i, (this_page_table, row_indices) in enumerate(zip(page_chunks, page_row_indices), start=1):
            is_first = (i == 1)
            is_last = (i == num_pages)
            if is_first:
                story.append(header_para)
                story.append(Spacer(1, first_spacer_h))
            story.append(PageWidthTable(this_page_table))
            # --- Compute page totals (footer) for this page ---
            footer_vals = ['Current page'] + \
                ['' for _ in range(len(logbook_header)-1)]
            footer_decimals = {}
            for col in numeric_cols:
                col_sum = Decimal("0.0")
                for idx in row_indices:
                    if idx < len(logbook_rows):
                        val = logbook_rows[idx][col]
                        if isinstance(val, Decimal):
                            col_sum += val
                        else:
                            try:
                                col_sum += Decimal(str(val))
                            except SoftTimeLimitExceeded:
                                raise
                            except Exception:
                                pass
                footer_decimals[col] = col_sum
                if col in (12, 13):
                    footer_vals[col] = str(int(col_sum))
                else:
                    footer_vals[col] = str(col_sum.quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP))

            # --- Prepare "Amount Forwarded" row using cumulative_vals before updating for this page ---
            forwarded_vals = dict(cumulative_vals)  # snapshot before updating
            forwarded_row = ['Amount Forwarded'] + \
                ['' for _ in range(len(logbook_header)-1)]
            for col in numeric_cols:
                if col in (12, 13):
                    forwarded_row[col] = str(int(forwarded_vals[col]))
                else:
                    forwarded_row[col] = str(forwarded_vals[col].quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP))

            # --- Prepare Running Total row (always last in reserved footer space) ---
            # Update cumulative_vals with the current page's footer_decimals (use raw Decimals)
            for col in numeric_cols:
                cumulative_vals[col] += footer_decimals[col]
            running_row = ['Running Total'] + \
                ['' for _ in range(len(logbook_header)-1)]
            for col in numeric_cols:
                if col in (12, 13):
                    running_row[col] = str(int(cumulative_vals[col]))
                else:
                    running_row[col] = str(cumulative_vals[col].quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP))

            # --- Combine all footer rows into a single Table ---
            footer_data = [footer_vals]
            if not is_first:
                footer_data.append(forwarded_row)
            footer_data.append(running_row)
            footer_table = Table(footer_data, colWidths=col_widths, hAlign='LEFT')
            footer_table.setStyle(footer_style)
            footer_table.setStyle(TableStyle([
                ('SPAN', (0, row), (3, row)) for row in range(len(footer_data))
            ]))
            # Align numeric columns for all rows
            for row_idx_ in range(len(footer_data)):
                for col in numeric_cols:
                    footer_table.setStyle(TableStyle([
                        ('ALIGN', (col, row_idx_), (col, row_idx_), 'RIGHT'),
                    ]))
            # Set background for Page Total (row 0) and Running Total (last row)
            footer_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.whitesmoke),
                ('BACKGROUND', (0, len(footer_data)-1),
                 (-1, len(footer_data)-1), colors.whitesmoke),
            ]))
            # Insert a fixed spacer to separate table and footer
            story.append(Spacer(1, footer_gap))
            story.append(PageWidthTable(footer_table))
            if not is_last:
                story.append(PageBreak())

    if include_training:
        from reportlab.platypus import KeepTogether, HRFlowable
        from .training_rows import standalone_endorsements, signed_record_content, simulator_addendum
        if simulator_sessions and 'simulators' in chosen_sections:
            if story:
                story.append(PageBreak())
            story.append(Paragraph('Simulator Sessions - Addendum', styles['Heading2']))
            story.append(simulator_addendum(simulator_sessions, doc.width - 12, lessons=lesson_records, include_remarks='remarks' in chosen_sections))
        from .training_rows import ground_training_records, ground_training_addendum
        ground_records = list(ground_training_records(user)) if 'ground' in chosen_sections else []
        if ground_records:
            if story:
                story.append(PageBreak())
            story.append(Paragraph('Ground Training - Addendum', styles['Heading2']))
            story.extend(ground_training_addendum(ground_records, doc.width - 12))
        records = list(standalone_endorsements(user)) if 'endorsements' in chosen_sections else []
        if records:
            if story:
                story.append(PageBreak())
            story.append(Paragraph('Signed Endorsements - Addendum', styles['Heading2']))
            for record in records:
                story.append(KeepTogether(signed_record_content(record, doc.width - 12)))
                story.append(HRFlowable(width='100%', thickness=.5, color=colors.lightgrey, spaceBefore=8, spaceAfter=8))

    if not story:
        story.append(Paragraph('No Records for the Selected Portions', styles['Heading2']))

    # build pdf
    if layout == 'traditional':
        def begin_traditional_page(canvas, doc_):
            canvas._d2l_traditional_page_side = None

        def finish_traditional_page():
            if getattr(doc.canv, '_d2l_traditional_page_side', None) == 'separator':
                return
            footer = title_page if doc.page == 1 and 'cover' in chosen_sections else add_later_page_number
            footer(doc.canv, doc)

        # Draw after the table identifies its side. Physical odd/even page numbers
        # are unreliable when optional cover or totals pages precede the spreads.
        doc.afterPage = finish_traditional_page
        doc.multiBuild(story, onFirstPage=begin_traditional_page, onLaterPages=begin_traditional_page)
    else:
        doc.multiBuild(story, onFirstPage=title_page if 'cover' in chosen_sections else add_later_page_number,
                       onLaterPages=add_later_page_number)

    pdf_bytes = buffer.getvalue()
    buffer.close()

    return pdf_bytes


def _retryable_render_error(exc):
    if isinstance(exc, (ConnectionError, TimeoutError, DatabaseOperationalError,
                        ConnectionClosedError, EndpointConnectionError,
                        ConnectTimeoutError, ReadTimeoutError)):
        return True
    if isinstance(exc, ClientError):
        code = exc.response.get('Error', {}).get('Code')
        status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode', 0)
        return status in (429, 500, 502, 503, 504) or code in (
            'SlowDown', 'Throttling', 'ThrottlingException', 'RequestTimeout',
        )
    return False


@app.task(bind=True, ignore_result=True, max_retries=2,
          soft_time_limit=600, time_limit=660)
def pdf_generate(self, user_pk, request_id=None):
    # Older queued messages contain only user_pk; create a receipt for them too.
    if request_id is None:
        job, _ = PDFRequest.objects.get_or_create(
            task_id=self.request.id or str(uuid.uuid4()), defaults={'user_id': user_pk},
        )
    else:
        job = PDFRequest.objects.get(pk=request_id)
    if job.user_id != user_pk:
        raise ValueError('PDF request owner mismatch')
    retry_number = self.request.retries
    claimed = PDFRequest.objects.filter(
        pk=job.pk, render_attempts=retry_number,
        status__in=[PDFRequest.Status.QUEUED, PDFRequest.Status.UNCONFIRMED,
                    PDFRequest.Status.RETRYING],
    ).update(status=PDFRequest.Status.PROCESSING,
             render_attempts=F('render_attempts') + 1, updated_at=timezone.now())
    if not claimed:
        return  # Duplicate delivery must not render or send again.

    sending = False
    rendering_complete = False
    try:
        user = User.objects.get(pk=user_pk)
        render_options = {'sections': job.sections} if job.sections is not None else {}
        if job.layout != 'standard':
            render_options['layout'] = job.layout
        pdf_bytes = _build_pdf(user, **render_options)
        rendering_complete = True
        email = EmailMessage(
            f'Logbook for {user.first_name} {user.last_name}',
            'Good luck on your interview!', 'noreply@direct2logbook.com',
            [user.email], reply_to=['noreply@direct2logbook.com'],
            headers={'Message-ID': make_msgid(idstring=str(job.pk), domain='direct2logbook.com')},
        )
        email.attach('Logbook.pdf', pdf_bytes, 'application/pdf')
        allowed_to_send = PDFRequest.objects.filter(
            pk=job.pk, status=PDFRequest.Status.PROCESSING,
            render_attempts=retry_number + 1,
        ).update(status=PDFRequest.Status.SENDING, updated_at=timezone.now())
        if not allowed_to_send:
            # The stale-job monitor closed this attempt while rendering.
            # Never let an old worker send after the user is allowed to retry.
            return
        sending = True
        sent = email.send(fail_silently=False)
        if sent != 1:
            # A zero result confirms this invocation did not submit a message.
            sending = False
            raise RuntimeError('Mail backend did not submit PDF email')
        PDFRequest.objects.filter(
            pk=job.pk, render_attempts=retry_number + 1,
            status__in=[PDFRequest.Status.SENDING, PDFRequest.Status.UNCERTAIN],
        ).update(status=PDFRequest.Status.SENT, updated_at=timezone.now())
    except Exception as exc:
        if (not rendering_complete and not isinstance(exc, SoftTimeLimitExceeded)
                and _retryable_render_error(exc) and retry_number < self.max_retries):
            allowed_to_retry = PDFRequest.objects.filter(
                pk=job.pk, status=PDFRequest.Status.PROCESSING,
                render_attempts=retry_number + 1,
            ).update(status=PDFRequest.Status.RETRYING, updated_at=timezone.now())
            if not allowed_to_retry:
                raise  # Recovery closed this attempt; do not reopen it.
            logger.warning('Retrying PDF rendering request_id=%s attempt=%s',
                           job.pk, retry_number + 1, exc_info=True)
            try:
                raise self.retry(
                    exc=exc, args=(user_pk,), kwargs={'request_id': str(job.pk)},
                    countdown=30 * (2 ** retry_number), retry=False,
                )
            except Retry:
                raise
            except Exception:
                # Publication can be ambiguous. A retry accepted by the broker
                # may already be processing, so never overwrite its newer state.
                PDFRequest.objects.filter(
                    pk=job.pk, status=PDFRequest.Status.RETRYING,
                    render_attempts=retry_number + 1,
                ).update(status=PDFRequest.Status.FAILED, updated_at=timezone.now())
                logger.exception('Could not schedule PDF retry request_id=%s', job.pk)
                raise
        PDFRequest.objects.filter(
            pk=job.pk, render_attempts=retry_number + 1,
            status__in=[PDFRequest.Status.PROCESSING, PDFRequest.Status.SENDING],
        ).update(
            status=PDFRequest.Status.UNCERTAIN if sending else PDFRequest.Status.FAILED,
            updated_at=timezone.now(),
        )
        logger.exception('PDF request failed request_id=%s', job.pk)
        raise
    return None


@app.task(ignore_result=True)
def celery_debug_probe(user_pk):
    # Light-weight probe to ensure the worker has the same env and can open the signature via storage
    info = _celery_env_report()
    details = {"env": info, "user": user_pk}
    try:
        user = User.objects.get(pk=user_pk)
        if Profile.objects.filter(user=user).exists():
            sig = Profile.objects.get(user=user)
            key = _derive_storage_key_from_signature(sig)
            details["sig_key"] = key
            if key:
                with default_storage.open(key, "rb") as fh:
                    chunk = fh.read(16)
                    details["sig_first_bytes_hex"] = chunk.hex()
    except Exception as e:
        details["error"] = str(e)
    logger.info("celery_debug_probe: %s", details)
    return details
