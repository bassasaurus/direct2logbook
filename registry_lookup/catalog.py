"""Download and validate the FAA's complete type-designator Appendix A."""
from dataclasses import dataclass
import calendar
from datetime import datetime
from html.parser import HTMLParser
import re
import json
from urllib.parse import urljoin, urlparse

from django.conf import settings

from .models import AircraftTypeDesignator

CATALOG_PAGE = 'https://www.faa.gov/regulations_policies/orders_notices/index.cfm/go/document.current/documentNumber/7360.1'


def catalog_due(now):
    from .services import state_path
    previous = AircraftTypeDesignator.objects.first()
    if previous is None:
        return True
    checked = previous.downloaded_at
    try:
        state = json.loads(state_path().read_text())
        if state['catalog_digest'] == previous.snapshot_digest:
            checked = max(checked, datetime.fromisoformat(state['catalog_checked_at']))
    except (OSError, ValueError, TypeError, KeyError):
        pass
    month = checked.year * 12 + checked.month - 1 + 6
    year, month = divmod(month, 12)
    month += 1
    due = checked.replace(year=year, month=month, day=min(checked.day, calendar.monthrange(year, month)[1]))
    return now >= due


@dataclass
class CatalogSnapshot:
    rows: list
    digest: str
    url: str
    order: str
    effective_on: object


class OrderLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        href = dict(attrs).get('href', '')
        url = urljoin(CATALOG_PAGE, href)
        parsed = urlparse(url)
        if (parsed.scheme == 'https' and parsed.netloc == 'www.faa.gov'
                and parsed.path.startswith('/documentLibrary/media/Order/')
                and '7360' in parsed.path and parsed.path.lower().endswith('.pdf')):
            self.links.add(url)


def parse_catalog(path, digest, url):
    import pdfplumber
    from .services import RegistryError
    catalog, expected_codes = {}, set()
    last_code, order, effective, page_count = None, None, None, 0
    with pdfplumber.open(path) as document:
        if len(document.pages) > 700:
            raise RegistryError('FAA designator document exceeds the page limit.')
        for number, page in enumerate(document.pages, 1):
            header = page.crop((0, 0, page.width, 75)).extract_text() or ''
            if 'Appendix A' not in header:
                page.close()
                if page_count:
                    break
                continue
            page_count += 1
            match = re.search(r'JO\s+7360\.1\s*([A-Z]+)', header)
            date = re.search(r'\b(\d{2}/\d{2}/\d{4})\b', header)
            if not match or not date or page.width != 612 or page.height != 792:
                raise RegistryError('FAA designator document layout changed; previous catalog retained.')
            page_order = 'JO 7360.1' + match[1]
            page_date = datetime.strptime(date[1], '%m/%d/%Y').date()
            if order and (order != page_order or effective != page_date):
                raise RegistryError('FAA designator pages identify inconsistent editions.')
            order, effective = page_order, page_date
            words = page.extract_words()
            headings = [word for word in words if word['text'] == 'MANUFACTURER,' and word['top'] < 180]
            if len(headings) != 1 or abs(headings[0]['x0'] - 323.14) > 2:
                raise RegistryError('FAA designator table columns changed; previous catalog retained.')
            # The FAA table has horizontal row boundaries but no vertical rules.
            # Explicit boundaries preserve multi-line rows and page continuations;
            # assigning by text proximity would attach models to the wrong code.
            model_words = [word for word in words if word['x0'] >= 323 and headings[0]['bottom'] + 5 < word['top'] < 720]
            if not model_words:
                raise RegistryError('FAA designator page has no model references.')
            # The final ZZZZ row has no bottom rule. Close the table after its
            # last reference, rather than silently dropping that final code.
            bottom = max(word['bottom'] for word in model_words) + 4
            tables = page.extract_tables({'vertical_strategy': 'explicit',
                'explicit_vertical_lines': [72, 113, 323, 540.1], 'horizontal_strategy': 'lines',
                'explicit_horizontal_lines': [bottom]})
            body = page.crop((72, headings[0]['bottom'] + 5, 113, 740)).extract_text() or ''
            page_codes = {line.strip().rstrip('*') for line in body.splitlines()
                          if re.fullmatch(r'[A-Z0-9]{1,4}\*?', line.strip())}
            expected_codes.update(page_codes)
            found_codes = set()
            for table in tables:
                for raw_code, _, raw_references in table:
                    code = (raw_code or '').strip().rstrip('*')
                    if code:
                        if not re.fullmatch(r'[A-Z0-9]{1,4}', code):
                            raise RegistryError('FAA designator table contains an unreadable code.')
                        last_code = code
                        found_codes.add(code)
                    if not last_code:
                        raise RegistryError('FAA designator references have no corresponding code.')
                    references = catalog.setdefault(last_code, [])
                    for line in (raw_references or '').splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        if ',' in line:
                            manufacturer, model = line.split(',', 1)
                            references.append({'manufacturer': manufacturer.strip(), 'model': model.strip(),
                                               'source_text': line, 'page': number})
                        elif references:
                            # Preserve wrapped reference text. An unrecognized name
                            # will not receive a guessed manufacturer/model match.
                            references[-1]['model'] += ' ' + line
                            references[-1]['source_text'] += '\n' + line
                        else:
                            references.append({'manufacturer': '', 'model': '', 'source_text': line, 'page': number})
            if page_codes != found_codes:
                raise RegistryError(f'FAA designator extraction mismatch on page {number}: {sorted(page_codes ^ found_codes)[:5]}.')
            page.close()  # Bound memory while processing the 400+ page source.
    minimum = getattr(settings, 'FAA_DESIGNATOR_MINIMUM_RECORDS', 2000)
    previous_count = AircraftTypeDesignator.objects.count()
    reference_count = sum(len(references) for references in catalog.values())
    if (not catalog or set(catalog) != expected_codes or len(catalog) < max(minimum, previous_count * .9)
            or reference_count < getattr(settings, 'FAA_DESIGNATOR_MINIMUM_REFERENCES', 5000)):
        raise RegistryError('FAA designator catalog is incomplete; previous catalog retained.')
    previous = AircraftTypeDesignator.objects.first()
    if previous and effective < previous.source_effective_on:
        raise RegistryError('Refusing to replace the designator catalog with an older edition.')
    return CatalogSnapshot([{'designator': code, 'references': references} for code, references in sorted(catalog.items())],
                           digest, url, order, effective)


def prepare_catalog(directory, path=None):
    from .services import RegistryError, download_faa
    import hashlib
    if path:
        if path.stat().st_size > 30 * 1024**2:
            raise RegistryError('FAA designator PDF exceeds the download limit.')
        with path.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        url = CATALOG_PAGE
    else:
        page = directory / 'type-order.html'
        download_faa(page, CATALOG_PAGE, 2 * 1024**2)
        links = OrderLinks()
        links.feed(page.read_text())
        if len(links.links) != 1:
            raise RegistryError('FAA current type-designator order link changed; review is required.')
        url = links.links.pop()
        path = directory / 'type-designators.pdf'
        digest, _ = download_faa(path, url, 30 * 1024**2)
    if AircraftTypeDesignator.objects.filter(snapshot_digest=digest).exists():
        return None  # Recheck nightly; parse only when the official PDF changes.
    return parse_catalog(path, digest, url)


def replace_catalog(snapshot, now):
    if snapshot is None:
        return
    AircraftTypeDesignator.objects.all().delete()
    AircraftTypeDesignator.objects.bulk_create([
        AircraftTypeDesignator(**row, source_url=snapshot.url, source_order=snapshot.order,
            source_effective_on=snapshot.effective_on, snapshot_digest=snapshot.digest, downloaded_at=now)
        for row in snapshot.rows], batch_size=500)
