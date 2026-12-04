"""Real XLS/Numbers fixtures and minimal OOXML exercise the upload boundary."""
from flights.tests.factories import with_part_91_default
import csv
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from csv_app.workbooks import read_upload, cell_text
from csv_app.validation import HEADERS, OPTIONAL_HEADERS, CSVValidationError, parse_csv
from csv_app.formats import prepare_csv
from csv_app.csv_import import confirm_csv_import
from csv_app.models import CSVImportBatch
from csv_app.tests.test_atomic_import import row
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from flights.models import Flight, AllTotal

FIXTURES = Path(__file__).parent / 'fixtures'


def xlsx_bytes(sheets=None, extras=None):
    """Small OOXML fixtures with explicit formula caches, not an Excel writer."""
    sheets = sheets or [('Flights',[HEADERS,row(**{'3':'KIAH-KCLL'})])]
    output = BytesIO()
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    with ZipFile(output,'w',ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' + ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(sheets)+1))+'</Types>')
        archive.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+''.join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i,(name,_) in enumerate(sheets,1))+'</sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(sheets)+1))+'</Relationships>')
        for i,(_,rows) in enumerate(sheets,1):
            xml=[]
            for r,values in enumerate(rows,1):
                cells=[]
                for c,value in enumerate(values,1):
                    column=''
                    while c:
                        c,remainder=divmod(c-1,26);column=chr(65+remainder)+column
                    ref=f'{column}{r}'
                    if isinstance(value,dict):
                        cached=f'<v>{value["cached"]}</v>' if 'cached' in value else ''
                        cells.append(f'<c r="{ref}"><f>{escape(value["formula"])}</f>{cached}</c>')
                    elif isinstance(value,(int,float)):
                        cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                    else:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
                xml.append(f'<row r="{r}">'+''.join(cells)+'</row>')
            archive.writestr(f'xl/worksheets/sheet{i}.xml',f'<worksheet xmlns="{ns}"><sheetData>'+''.join(xml)+'</sheetData></worksheet>')
        for name,value in (extras or {}).items():archive.writestr(name,value)
    return output.getvalue()


class WorkbookReaderTests(SimpleTestCase):
    def test_old_numbers_storage_has_actionable_export_instructions(self):
        from numbers_parser.exceptions import UnsupportedError
        with patch('numbers_parser.Document', side_effect=UnsupportedError('Pre-BNC storage is unsupported')):
            with self.assertRaisesRegex(CSVValidationError, r'older format.*Excel \(\.xlsx\) or CSV'):
                read_upload((FIXTURES/'logbook.numbers').read_bytes(), 'old.numbers')

    def test_real_xls_and_numbers_dates_durations_and_exact_landings(self):
        for suffix in ('xls','numbers'):
            with self.subTest(suffix=suffix):
                tables=read_upload((FIXTURES/f'logbook.{suffix}').read_bytes(),f'logbook.{suffix}')
                self.assertEqual(len(tables),1)
                _,content=prepare_csv(tables[0]['content'])
                record=parse_csv(content)[0][0]
                self.assertEqual(record['date'],date(2026,10,20))
                self.assertEqual(record['duration'],Decimal('1.5'))
                self.assertEqual((record['landings_night'],record['night_full_stop_count']),(3,1))

    def test_xlsx_and_common_typo_extension(self):
        for suffix in ('xlsx','xlxs'):
            table=read_upload(xlsx_bytes(),f'logbook.{suffix}')[0]
            self.assertEqual(parse_csv(prepare_csv(table['content'])[1])[0][0]['duration'],Decimal('1.5'))

    def test_only_saved_formula_values_are_imported(self):
        values=row(**{'3':'KIAH-KCLL'});values[4]={'formula':'1+0.5','cached':'1.5'}
        content=read_upload(xlsx_bytes([('Flights',[HEADERS,values])]),'flight.xlsx')[0]['content']
        self.assertNotIn('1+0.5',content)
        self.assertEqual(parse_csv(prepare_csv(content)[1])[0][0]['duration'],Decimal('1.5'))
        values[4]={'formula':'1+0.5'}
        with self.assertRaisesRegex(CSVValidationError,'Recalculate'):
            read_upload(xlsx_bytes([('Flights',[HEADERS,values])]),'flight.xlsx')

    def test_rejects_renamed_macros_corrupt_files_and_wrong_content(self):
        for filename,raw in [('file.xlsx',b'not a workbook'),('file.xls',b'not xls'),('file.numbers',xlsx_bytes()),('file.xlsm',xlsx_bytes()),
                             ('renamed.xlsx',xlsx_bytes(extras={'xl/vbaProject.bin':b'not executable'}))]:
            with self.subTest(filename=filename),self.assertRaises(CSVValidationError):read_upload(raw,filename)

    def test_archive_and_table_limits_apply_before_large_allocations(self):
        with patch('csv_app.workbooks.MAX_BYTES',100),self.assertRaises(CSVValidationError):
            read_upload(b'0'*101,'file.xls')
        with patch('csv_app.workbooks.MAX_COLUMNS',2),self.assertRaises(CSVValidationError):
            read_upload(xlsx_bytes(),'file.xlsx')
        with patch('csv_app.workbooks.MAX_ROWS',0),self.assertRaises(CSVValidationError):
            read_upload(xlsx_bytes(),'file.xlsx')
        with patch('csv_app.workbooks.MAX_BYTES',3000),self.assertRaises(CSVValidationError):
            read_upload(xlsx_bytes(extras={'padding':b'0'*25000}),'file.xlsx')

    def test_scalar_conversion_keeps_dates_times_zeros_and_identifiers(self):
        self.assertEqual(cell_text(date(2026,11,28)),'2026-11-28')
        self.assertEqual(cell_text(timedelta(hours=1,minutes=30)),'1:30')
        self.assertEqual(cell_text(123,'000000'),'000123')
        self.assertEqual(cell_text('N00123'),'N00123')
        self.assertEqual(cell_text(False),'No')
        self.assertEqual(cell_text(0),'0')


@override_settings(SECURE_SSL_REDIRECT=False)
class WorkbookWizardTests(TestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('workbook-import'))
        seed_records(self.user)
        self.client.force_login(self.user)

    def upload(self,raw,name):
        return self.client.post(reverse('csv_inspect'),{'file':SimpleUploadedFile(name,raw)})

    def test_real_files_go_through_preview_and_import_with_correct_totals(self):
        for suffix in ('xls','numbers','xlsx'):
            with self.subTest(suffix=suffix):
                # New account per case also verifies that account-owned records are resolved.
                if suffix!='xls':
                    self.user=with_part_91_default(get_user_model().objects.create_user('workbook-'+suffix))
                    seed_records(self.user);self.client.force_login(self.user)
                raw=xlsx_bytes() if suffix=='xlsx' else (FIXTURES/f'logbook.{suffix}').read_bytes()
                response=self.upload(raw,'logbook.'+suffix)
                self.assertEqual(response.status_code,200)
                self.assertTrue(response.context['preview_ready'],response.context['inspect_form'].errors)
                batch=response.context['batch']
                self.assertFalse(Flight.objects.filter(user=self.user).exists())
                confirm_csv_import(SimpleNamespace(user=self.user),batch.pk)
                flight=Flight.objects.get(user=self.user)
                self.assertEqual(flight.duration,Decimal('1.5'))
                self.assertEqual(AllTotal.objects.get(user=self.user,total='All').total_time,Decimal('1.5'))
                self.assertEqual(flight.registration.registration,'N12345')
                if suffix!='xlsx':self.assertEqual((flight.landings_night,flight.night_full_stop_count),(3,1))
                repeated=self.upload(raw,'renamed.'+suffix)
                self.assertIn('already been imported',repeated.context['duplicate_upload'])
                self.assertEqual(Flight.objects.filter(user=self.user).count(),1)

    def test_multiple_sheets_require_selection_without_reupload(self):
        raw=xlsx_bytes([('Notes',[['Notes'],['Choose Flights']]),('Flights',[HEADERS,row(**{'3':'KIAH-KCLL'})])])
        response=self.upload(raw,'multi.xlsx')
        self.assertContains(response,'Choose Worksheet or Table')
        batch=response.context['workbook_batch']
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        url=reverse('csv_workbook',args=[batch.pk])
        self.assertContains(self.client.post(url,{'worksheet':'-1'}),'Choose a worksheet or table.')
        chosen=self.client.post(url,{'worksheet':'1'})
        self.assertTrue(chosen.context['preview_ready'])
        batch.refresh_from_db()
        self.assertNotIn('workbook_tables',batch.source_metadata)
        self.assertEqual(batch.pk,chosen.context['batch'].pk)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        confirm_csv_import(SimpleNamespace(user=self.user),batch.pk)
        self.assertEqual(Flight.objects.filter(user=self.user).count(),1)

    def test_selection_is_account_owned_and_expires(self):
        response=self.upload(xlsx_bytes([('One',[HEADERS,row()]),('Two',[HEADERS,row()])]),'multi.xlsx')
        batch=response.context['workbook_batch'];url=reverse('csv_workbook',args=[batch.pk])
        other=with_part_91_default(get_user_model().objects.create_user('workbook-other'));self.client.force_login(other)
        self.assertEqual(self.client.post(url,{'worksheet':'0'}).status_code,404)
        self.client.force_login(self.user)
        CSVImportBatch.objects.filter(pk=batch.pk).update(created_at=timezone.now()-timedelta(minutes=11))
        self.assertContains(self.client.post(url,{'worksheet':'0'}),'This preview expired.')
        self.assertEqual(Flight.objects.count(),0)
