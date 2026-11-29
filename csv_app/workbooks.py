"""Bounded spreadsheet extraction into the existing text-file import wizard.

No spreadsheet formulas, macros or external links are executed. Binary files
are discarded after extraction; staged data uses the normal preview lifetime.
"""
import csv
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile

from .validation import CSVValidationError, MAX_BYTES, MAX_ROWS

EXTENSIONS = {'.csv', '.tsv', '.txt', '.xls', '.xlsx', '.xlxs', '.numbers'}
MAX_COLUMNS = 256
MAX_CELLS = 1_000_000
MAX_TABLES = 50


def cell_text(value, number_format=''):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(sep=' ')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat(timespec='minutes')
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
        if seconds < 0 or seconds % 60:
            raise CSVValidationError('Use nonnegative durations in whole minutes.')
        minutes = int(seconds // 60)
        return f'{minutes // 60}:{minutes % 60:02d}'
    # Preserve identifiers whose visible leading zeros are encoded in an Excel format.
    if isinstance(value, (int, float)):
        if re.fullmatch(r'0{2,}', number_format) and float(value).is_integer():
            return str(int(value)).zfill(len(number_format))
        return format(value, '.15g') if isinstance(value, float) else str(value)
    return str(value)


def checked_archive(raw):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if (len(entries) > 3000 or sum(item.file_size for item in entries) > min(64 * 1024 * 1024, MAX_BYTES * 8)
                    or any(item.flag_bits & 1 for item in entries)):
                raise CSVValidationError('This workbook is too large when expanded or is password protected. Export the flight table as CSV.')
            return {item.filename for item in entries}
    except BadZipFile:
        raise CSVValidationError('This is not a readable spreadsheet file. Save it again or export CSV.') from None


def serialize_table(rows):
    """Trim blank outer rows/columns while retaining alignment and interior gaps."""
    output = StringIO()
    writer = csv.writer(output)
    kept = []
    width = 0
    for index, values in enumerate(rows):
        if index > MAX_ROWS + 100:
            raise CSVValidationError(f'A worksheet can contain at most {MAX_ROWS:,} flights. Remove unused rows or split the file.')
        row = list(values)
        if len(row) > MAX_COLUMNS or (index + 1) * len(row) > MAX_CELLS:
            raise CSVValidationError('This worksheet has too many cells. Export only the logbook columns.')
        if any(value.strip() for value in row):
            width = max(width, max(i + 1 for i, value in enumerate(row) if value.strip()))
        kept.append(row)
    while kept and not any(value.strip() for value in kept[-1]):
        kept.pop()
    while kept and not any(value.strip() for value in kept[0]):
        kept.pop(0)
    if not kept:
        return ''
    if sum(any(value.strip() for value in row) for row in kept) - 1 > MAX_ROWS:
        raise CSVValidationError(f'Include at most {MAX_ROWS:,} flights in a worksheet.')
    for row in kept:
        writer.writerow(row[:width] + [''] * max(0, width-len(row)))
        if output.tell() > MAX_BYTES:
            raise CSVValidationError('The extracted worksheet exceeds the import size limit. Split the file.')
    result = output.getvalue()
    if len(result.encode('utf-8')) > MAX_BYTES:
        raise CSVValidationError('The extracted worksheet exceeds the import size limit. Split the file.')
    return result


def read_upload(raw, filename):
    if len(raw) > MAX_BYTES:
        raise CSVValidationError(f'The file must be no larger than {MAX_BYTES // (1024 * 1024)} MB.')
    suffix = Path(filename).suffix.lower()
    if suffix not in EXTENSIONS:
        raise CSVValidationError('Choose a CSV, TSV, TXT, XLS, XLSX or Numbers file.')
    if suffix in ('.csv', '.tsv', '.txt'):
        try:
            return [{'name': filename, 'content': raw.decode('utf-8-sig')}]
        except UnicodeDecodeError:
            raise CSVValidationError('Save the text file with UTF-8 encoding.') from None
    try:
        if suffix in ('.xlsx', '.xlxs'):
            names = checked_archive(raw)
            if any('vbaproject' in name.lower() or '/macrosheets/' in name.lower() for name in names):
                raise CSVValidationError('Save a copy without macros, or export the flight table as CSV.')
            if 'xl/workbook.xml' not in names:
                raise CSVValidationError('This file is not an XLSX workbook.')
            tables = read_xlsx(raw)
        elif suffix == '.xls':
            if not raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):
                raise CSVValidationError('This file is not an XLS workbook. Save it as XLSX or CSV.')
            tables = read_xls(raw)
        else:
            names = checked_archive(raw)
            if not any(name.endswith('.iwa') for name in names):
                raise CSVValidationError('Use a current Numbers file, or export the table as Excel or CSV.')
            tables = read_numbers(raw)
        result = []
        total_size = 0
        for name, rows in tables:
            content = serialize_table(rows)
            if not content:
                continue
            total_size += len(content.encode('utf-8'))
            if len(result) >= MAX_TABLES or total_size > MAX_BYTES:
                raise CSVValidationError('This workbook has too much table data. Export only the flight worksheet.')
            result.append({'name': name, 'content': content})
        if not result:
            raise CSVValidationError('No data was found in this workbook.')
        return result
    except CSVValidationError:
        raise
    except Exception:
        # Reader exceptions may contain cell contents; keep them out of logs/UI.
        raise CSVValidationError('This spreadsheet could not be read. Remove any password, save it again, or export CSV.') from None


def read_xlsx(raw):
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    cached = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    try:
        if len(workbook.worksheets) > MAX_TABLES:
            raise CSVValidationError('This workbook has too many worksheets. Export the flight worksheet.')
        for sheet, values in zip(workbook.worksheets, cached.worksheets):
            if (sheet.max_column or 0) > MAX_COLUMNS or (sheet.max_row or 0) > MAX_ROWS+101:
                raise CSVValidationError('This worksheet is too large. Remove unused rows/columns or export CSV.')
            def rows():
                for row, saved in zip(sheet.iter_rows(), values.iter_rows()):
                    result = []
                    for cell, stored in zip(row, saved):
                        value = cell.value
                        if cell.data_type == 'f':
                            if stored.value is None:
                                raise CSVValidationError(f'Recalculate and save the workbook before importing ({sheet.title}, {cell.coordinate}).')
                            value = stored.value
                        if cell.data_type == 'e' or stored.data_type == 'e':
                            raise CSVValidationError(f'Correct the spreadsheet error at {sheet.title}, {cell.coordinate}.')
                        result.append(cell_text(value, cell.number_format))
                    yield result
            yield sheet.title, rows()
    finally:
        workbook.close()
        cached.close()


def read_xls(raw):
    import xlrd
    workbook = xlrd.open_workbook(file_contents=raw, on_demand=True, formatting_info=True)
    try:
        if workbook.nsheets > MAX_TABLES:
            raise CSVValidationError('This workbook has too many worksheets. Export the flight worksheet.')
        for index in range(workbook.nsheets):
            sheet = workbook.sheet_by_index(index)
            if sheet.ncols > MAX_COLUMNS or sheet.nrows > MAX_ROWS+101:
                raise CSVValidationError('This worksheet is too large. Remove unused rows/columns or export CSV.')
            def rows():
                for row in sheet.get_rows():
                    result = []
                    for cell in row:
                        if cell.ctype == xlrd.XL_CELL_ERROR:
                            raise CSVValidationError('Correct spreadsheet error cells before importing.')
                        value = cell.value
                        xf = workbook.xf_list[cell.xf_index]
                        formatting = workbook.format_map.get(xf.format_key)
                        number_format = formatting.format_str if formatting else ''
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            if re.search(r'\[[hms]+\]', number_format, re.I):
                                value = timedelta(days=value)
                            else:
                                value = xlrd.xldate_as_datetime(value, workbook.datemode)
                                if cell.value < 1:
                                    value = value.time()
                        elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                            value = bool(value)
                        result.append(cell_text(value, number_format))
                    yield result
            yield sheet.name, rows()
            workbook.unload_sheet(index)
    finally:
        workbook.release_resources()


def read_numbers(raw):
    from numbers_parser import Document
    from numbers_parser.exceptions import UnsupportedError
    with TemporaryDirectory(prefix='d2l-import-') as directory:
        path = Path(directory) / 'upload.numbers'
        path.write_bytes(raw)
        try:
            workbook = Document(path)
        except UnsupportedError:
            raise CSVValidationError(
                'This Numbers file uses an unsupported older format. Open it in Numbers and export as Excel (.xlsx) or CSV.'
            ) from None
        count = 0
        for sheet in workbook.sheets:
            for table in sheet.tables:
                count += 1
                if count > MAX_TABLES or table.num_cols > MAX_COLUMNS or table.num_rows > MAX_ROWS+101:
                    raise CSVValidationError('This Numbers document has too much table data. Export the flight table.')
                if table.num_cols * table.num_rows > MAX_CELLS:
                    raise CSVValidationError('This Numbers table has too many cells. Export the flight table.')
                def rows():
                    for row in table.rows():
                        values = []
                        for cell in row:
                            if cell.is_formula and cell.value is None:
                                raise CSVValidationError('Recalculate and save the Numbers document before importing.')
                            values.append(cell_text(cell.value))
                        yield values
                yield f'{sheet.name} / {table.name}', rows()
