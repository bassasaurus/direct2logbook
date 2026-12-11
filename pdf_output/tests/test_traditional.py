"""Facing pages must align, retain detail, and count each flight once."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
import uuid
import re

import pdfplumber
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from reportlab.lib.pagesizes import landscape, letter
from reportlab.platypus import SimpleDocTemplate, Table

from pdf_output.forms import PDFExportForm
from pdf_output.models import PDFRequest
from pdf_output.traditional import traditional_logbook


class AircraftStub(SimpleNamespace):
    def __str__(self):
        return 'C172'


def flight(index=1, **changes):
    data = dict(pk=index, date=date(2026,12,1), aircraft_type=AircraftStub(
        aircraft_category='A',aircraft_class='SEL'),registration='TEST123',route='IAH-AUS-DFW',
        duration=Decimal('1.5'), night=Decimal('.2'),instrument=Decimal('.1'),simulated_instrument=0,
        landings_day=2,landings_night=1,cross_country=True,solo=False,pilot_in_command=True,
        second_in_command=False,dual=False,instructor=False,remarks='',hold=False,intercepting_tracking=False,
        approach_set=SimpleNamespace(all=lambda:[]),holding_set=SimpleNamespace(all=lambda:[]))
    data.update(changes)
    return SimpleNamespace(**data)


class TraditionalLayoutTests(SimpleTestCase):
    def build(self, flights, **kwargs):
        story=traditional_logbook(flights,736.8,474,**kwargs)
        stream=BytesIO()
        SimpleDocTemplate(stream,pagesize=landscape(letter),leftMargin=21.6,rightMargin=21.6,
            topMargin=36,bottomMargin=90).build(story[:])
        return stream.getvalue(),[item for item in story if isinstance(item,Table)]

    def test_one_spread_aligns_both_pages_and_preserves_intermediate_route(self):
        data,tables=self.build([flight(),flight(2)])
        self.assertEqual(len(tables),2)
        self.assertEqual(tables[0]._argH,tables[1]._argH)
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages),2)
            self.assertEqual((pdf.pages[0].width,pdf.pages[0].height),(792,612))
            self.assertIn('Category',pdf.pages[0].extract_text())
            self.assertIn('IAH-AUS-DFW',pdf.pages[0].extract_text())
            self.assertNotIn('IAH-AUS-DFW',pdf.pages[1].extract_text())
            self.assertNotIn('Route:',pdf.pages[1].extract_text())
        self.assertEqual(tables[0]._cellvalues[-3][4],'3.0')
        self.assertEqual(tables[0]._cellvalues[-1][4],'3.0')
        self.assertEqual(tables[1]._cellvalues[-1][7],'3.0')

    def test_traditional_aircraft_cell_omits_cumulative_category_hours(self):
        data,tables=self.build([flight(cumulative_category_hours=Decimal('9876.5'))])
        self.assertEqual(tables[0]._cellvalues[2][1].getPlainText(),'C172')
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertNotIn('9876.5',' '.join(page.extract_text() or '' for page in pdf.pages))

    def test_eight_airport_route_wraps_in_single_route_column_not_remarks(self):
        route='IAH-AUS-DFW-OKC-DEN-SLC-LAS-LAX'
        data,tables=self.build([flight(route=route)])
        self.assertEqual(len(tables),2)
        self.assertEqual(tables[0]._cellvalues[2][3].getPlainText().replace('\n',''),route)
        self.assertEqual(len(tables[0]._colWidths),17)
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages),2)
            left=re.sub(r'\s+', '', pdf.pages[0].crop((161.6,0,271.6,612)).extract_text())
            self.assertIn(route,left)
            self.assertNotIn('IAH',pdf.pages[1].extract_text())
        self.assertEqual(tables[0]._argH,tables[1]._argH)

    def test_fifteenth_flight_starts_another_matched_spread_with_carried_totals(self):
        _,tables=self.build([flight(index) for index in range(15)])
        self.assertEqual(len(tables),4)
        self.assertEqual(tables[2]._cellvalues[-2][4],'21.0')
        self.assertEqual(tables[2]._cellvalues[-1][4],'22.5')
        self.assertEqual(tables[3]._cellvalues[-1][7],'22.5')

    def test_long_remarks_continue_without_clipping_or_double_counting(self):
        text=' '.join(f'word{index}' for index in range(1600))
        data,tables=self.build([flight(remarks=text)])
        self.assertGreater(len(tables),2)
        self.assertTrue(all(tables[i]._argH==tables[i+1]._argH for i in range(0,len(tables),2)))
        self.assertEqual(tables[-2]._cellvalues[-1][4],'1.5')
        with pdfplumber.open(BytesIO(data)) as pdf:
            output='\n'.join(page.extract_text() or '' for page in pdf.pages)
            self.assertIn('word0',output)
            self.assertIn('word1599',output)
        hidden,_=self.build([flight(remarks='PRIVATE NOTE')],include_remarks=False)
        with pdfplumber.open(BytesIO(hidden)) as pdf:
            self.assertNotIn('PRIVATE NOTE','\n'.join(page.extract_text() or '' for page in pdf.pages))

    def test_signed_lesson_and_signature_stay_in_the_remarks_cell(self):
        payload = {
            'document': {'kind':'LES','instructor_name':'TEST Instructor','instructor_certificate':'0000000CFI'},
            'body':'TEST ONLY Lesson details: navigation and landings.',
            'strokes':[[[.1,.2],[.7,.5]]], 'aspect_ratio':3,
            'signed_at':'2026-12-01T18:00:00Z',
            'signing_audit':{'training_record':{'duration':'1.5'}},
        }
        record=SimpleNamespace(kind='LES',flight_number=1,signed_data=payload,fingerprint='a'*64)
        data,tables=self.build([flight()],lessons={1:record})
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages),2)
            left=pdf.pages[0].extract_text()
            right=pdf.pages[1].extract_text()
            self.assertNotIn('TEST Instructor',left)
            self.assertIn('navigation and landings',right)
            self.assertIn('TEST Instructor',right)
            self.assertIn('a'*64,right)
            self.assertEqual(len(pdf.pages[0].images),0)
            self.assertEqual(len(pdf.pages[1].images),1)
        self.assertEqual(tables[0]._argH,tables[1]._argH)
        self.assertEqual(tables[0]._cellvalues[-1][4],'1.5')

    def test_compact_lessons_fit_more_flights_without_losing_signed_text(self):
        from pdf_output.training_rows import signed_record_content
        text='TEST ONLY - Lesson details: Steep turns; slow flight; power-on and power-off stalls; crosswind landings.'
        payload={'document':{'kind':'LES','instructor_name':'TEST Instructor','instructor_certificate':'0000000CFI'},
                 'body':text,'strokes':[[[.1,.2],[.7,.5]]],'aspect_ratio':3,
                 'signed_at':'2026-12-01T18:00:00Z','signing_audit':{'training_record':{'duration':'1.5'}}}
        record=SimpleNamespace(kind='LES',flight_number=1,signed_data=payload,fingerprint='b'*64)
        flights=[flight(index) for index in range(8)]
        lessons={item.pk:record for item in flights}
        compact,tables=self.build(flights,lessons=lessons)
        with patch('pdf_output.training_rows.signed_record_content',side_effect=lambda record,width,**kwargs:
                   signed_record_content(record,width)):
            _,old_tables=self.build(flights,lessons=lessons)
        self.assertLess(len(tables),len(old_tables))
        self.assertEqual(payload['body'],text)
        with pdfplumber.open(BytesIO(compact)) as pdf:
            for page in pdf.pages[1::2]:
                printed=' '.join((page.extract_text() or '').split())
                self.assertIn('Steep turns; slow flight;',printed)
        normal=signed_record_content(record,278)
        tight=signed_record_content(record,278,compact=True)
        self.assertEqual(normal[0].style.fontSize,8.5)
        self.assertEqual(tight[0].style.fontSize,6.5)
        self.assertEqual(tight[2].getPlainText(),normal[2].getPlainText())

    def test_inline_lesson_omits_repeated_flight_fields_and_uses_a_smaller_hash(self):
        from pdf_output.training_rows import signed_record_content
        payload={'document':{'kind':'LES','detail_1':'Steep turns; stalls; crosswind landings.',
                    'instructor_name':'TEST Instructor','instructor_certificate':'0000000CFI'},
                 'body':'On Dec 1 I provided training in C172. Lesson details: Steep turns; stalls; crosswind landings.',
                 'strokes':[[[.1,.2],[.7,.5]]],'aspect_ratio':3,'signed_at':'2026-12-01T18:00:00Z',
                 'signing_audit':{'training_record':{'aircraft':'C172','registration':'TEST123','route':'IAH-AUS-DFW'}}}
        record=SimpleNamespace(kind='LES',flight_number=987,signed_data=payload,fingerprint='c'*64)
        original=repr(payload)
        content=signed_record_content(record,278,compact=True,inline_lesson=True)
        text=' '.join(item.getPlainText() for item in content if hasattr(item,'getPlainText'))
        self.assertIn(payload['document']['detail_1'],text)
        for repeated in ('987','C172','TEST123','IAH-AUS-DFW','Linked Flight Details','Lesson Details'):
            self.assertNotIn(repeated,text)
        self.assertEqual(content[-1].style.fontSize,5)
        self.assertLess(content[-1].style.fontSize,content[0].style.fontSize)
        self.assertIn('c'*64,content[-1].getPlainText())
        self.assertEqual(repr(payload),original)

    def test_compact_signature_can_stay_close_to_credentials_without_changing_the_record(self):
        from pdf_output.training_rows import signed_record_content
        payload={'document':{'kind':'LES','details':{'detail_1':'Slow flight and stalls.'},
                    'instructor_name':'TEST Instructor','instructor_certificate':'0000000CFI'},
                 'body':'Original signed wording.', 'strokes':[[[.1,.2],[.7,.5]]],
                 'aspect_ratio':3,'signed_at':'2026-12-01T18:00:00Z'}
        record=SimpleNamespace(kind='LES',flight_number=1,signed_data=payload,fingerprint='d'*64)
        original=repr(payload)
        normal=signed_record_content(record,700,compact=True,inline_lesson=True)
        near=signed_record_content(record,700,compact=True,inline_lesson=True,signature_near_credentials=True)
        self.assertLess(sum(near[1]._colWidths),sum(normal[1]._colWidths))
        self.assertEqual(near[1].hAlign,'LEFT')
        self.assertEqual(near[1]._colWidths[1],normal[1]._colWidths[1])
        self.assertEqual(near[-1].getPlainText(),normal[-1].getPlainText())
        narrow=signed_record_content(record,180,compact=True,inline_lesson=True,signature_near_credentials=True)
        self.assertLessEqual(sum(narrow[1]._colWidths),180)
        self.assertEqual(repr(payload),original)

    def test_inline_credentials_have_name_certificate_and_labeled_saved_date_without_instructor_prefix(self):
        from pdf_output.training_rows import signed_record_content
        for date_type,label in [('RE','Recent Experience Through'),('Exp.','Certificate Expires')]:
            with self.subTest(date_type=date_type):
                payload={'document':{'kind':'LES','detail_1':'Steep turns and stalls.',
                            'instructor_name':'TEST Signer','instructor_certificate':'0000000CFI',
                            'instructor_date_type':date_type,'instructor_end_date':'2027-02-28'},
                         'body':'Original signed wording','strokes':[[[.1,.2],[.7,.5]]],'aspect_ratio':3,
                         'signed_at':'2026-12-01T18:00:00Z'}
                record=SimpleNamespace(kind='LES',flight_number=1,signed_data=payload,fingerprint='d'*64)
                original=repr(payload)
                content=signed_record_content(record,278,compact=True,inline_lesson=True)
                credential=content[1]._cellvalues[0][0].getPlainText()
                self.assertNotIn('Instructor:',credential)
                self.assertIn('TEST Signer',credential)
                self.assertIn('0000000CFI',credential)
                self.assertIn(label+' Feb 28, 2027',credential)
                self.assertEqual(repr(payload),original)

    def test_all_supported_category_columns_use_short_headings_in_requested_order(self):
        from flights.aircraft_classification import SUMMARY_CLASSIFICATIONS
        from pdf_output.traditional import DEFAULT_CATEGORIES
        _,tables=self.build([flight()])
        self.assertEqual(set(DEFAULT_CATEGORIES),set(SUMMARY_CLASSIFICATIONS))
        headers=[cell.getPlainText() for cell in tables[0]._cellvalues[1][5:-2]]
        self.assertEqual(headers,['ASEL','AMEL','ASES','AMES','HELO','GYRO','GL','PL','BALLOON','AIRSHIP'])
        self.assertAlmostEqual(sum(tables[0]._colWidths),736.8)

    def test_four_approach_types_and_counts_are_retained(self):
        approaches=[SimpleNamespace(approach_type=kind,number=index,airport='IAH',runway='27')
                    for index,kind in enumerate(('ILS','LOC','VOR','RNAV'),1)]
        data,_=self.build([flight(approach_set=SimpleNamespace(all=lambda:approaches))])
        with pdfplumber.open(BytesIO(data)) as pdf:
            text=re.sub(r'\s+', ' ', pdf.pages[1].extract_text())
            for index,kind in enumerate(('ILS','LOC','VOR','RNAV'),1):
                self.assertIn(kind,text)
                self.assertIn(f'{index} x',text)

    def test_previous_totals_and_new_categories_are_carried_without_fabricated_landings(self):
        balance=SimpleNamespace(aircraft_type=SimpleNamespace(aircraft_category='A',aircraft_class='MES'),
            total_time=Decimal('10'),pilot_in_command=Decimal('8'))
        _,tables=self.build([flight()],opening_balances=[balance])
        self.assertEqual(tables[0]._cellvalues[-2][4],'10.0')
        self.assertEqual(tables[0]._cellvalues[-1][4],'11.5')
        self.assertEqual(tables[0]._cellvalues[-2][-2:],['',''])
        self.assertEqual(tables[1]._cellvalues[-1][7],'9.5')

    def test_layout_selection_rejects_unknown_and_defaults_old_clients(self):
        for value,valid in [('traditional',True),('standard',True),('unknown',False)]:
            form=PDFExportForm({'sections':['flights'],'layout':value})
            self.assertEqual(form.is_valid(),valid,form.errors)
        form=PDFExportForm({'sections':['flights']})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['layout'],'standard')


@override_settings(SECURE_SSL_REDIRECT=False)
class TraditionalRequestTests(TestCase):
    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_layout_is_saved_and_cannot_change_an_existing_queued_request(self,queue):
        user=get_user_model().objects.create_user('traditional-test',email='test@example.invalid')
        self.client.force_login(user)
        url=reverse('pdf',args=[user.pk])
        self.assertEqual(self.client.post(url,{'sections':['flights'],'layout':'bad'}).status_code,400)
        self.assertFalse(PDFRequest.objects.exists())
        response=self.client.post(url,{'sections':['flights'],'layout':'traditional'})
        self.assertEqual(response.status_code,202)
        self.assertEqual(PDFRequest.objects.get().layout,'traditional')
        self.client.post(url,{'sections':['flights'],'layout':'standard'})
        self.assertEqual(PDFRequest.objects.get().layout,'traditional')
        queue.assert_called_once()

    @patch('pdf_output.pdf_generate_task._build_pdf',return_value=b'%PDF-test')
    @patch('pdf_output.pdf_generate_task.EmailMessage.send',return_value=1)
    def test_worker_passes_the_persisted_format_to_renderer_once(self,send,render):
        from pdf_output.pdf_generate_task import pdf_generate
        user=get_user_model().objects.create_user('traditional-worker',email='test@example.invalid')
        job=PDFRequest.objects.create(user=user,task_id=str(uuid.uuid4()),sections=['flights'],layout='traditional')
        pdf_generate.run(user.pk,request_id=str(job.pk))
        pdf_generate.run(user.pk,request_id=str(job.pk))
        render.assert_called_once_with(user,sections=['flights'],layout='traditional')
        send.assert_called_once()


from . import test_export_sections as fixtures


class TraditionalExportIntegrationTests(TestCase):
    setUp = fixtures.PDFSectionRenderingTests.setUp

    def test_compact_current_page_and_running_totals_use_matching_printed_sizes(self):
        from pdf_output.pdf_generate_task import _build_pdf
        data=_build_pdf(self.user,sections=['flights'],layout='standard')
        with pdfplumber.open(BytesIO(data)) as pdf:
            checked=0
            for page in pdf.pages:
                words=page.extract_words(extra_attrs=['size'])
                current=next((word for word in words if word['text']=='Current'),None)
                running=next((word for word in words if word['text']=='Running'),None)
                if current is None or running is None:
                    continue
                sizes=[word['size'] for word in words if abs(word['top']-current['top'])<1 or abs(word['top']-running['top'])<1]
                self.assertTrue(sizes)
                self.assertLess(max(sizes)-min(sizes),.01)
                checked+=1
            self.assertGreater(checked,0)

    def test_pilot_signature_is_only_on_the_first_page_of_each_facing_spread(self):
        import base64
        import hashlib
        from PIL import Image
        from unittest.mock import PropertyMock
        from flights.models import Flight
        from profile.models import Profile
        from pdf_output.pdf_generate_task import _build_pdf
        image=BytesIO()
        Image.new('RGB',(20,10),color='black').save(image,format='PNG')
        signature='data:image/png;base64,'+base64.b64encode(image.getvalue()).decode()
        signature_hash=hashlib.sha256(image.getvalue()).hexdigest()
        self.user.first_name='TEST';self.user.last_name='Pilot'
        Flight.objects.bulk_create([Flight(user=self.user,date=date(2026,11,30),duration='1',
            aircraft_type=self.aircraft,registration=self.tail,route='IAH-MCO',pilot_in_command=True)
            for _ in range(15)])
        for sections in (['flights'],['cover','flights'],['totals','flights'],
                         ['cover','totals','flights','simulators']):
            with self.subTest(sections=sections),patch.object(Profile,'rendered_signature',new_callable=PropertyMock,return_value=signature):
                data=_build_pdf(self.user,sections=sections,layout='traditional')
                with pdfplumber.open(BytesIO(data)) as pdf:
                    sides=[]
                    for page in pdf.pages:
                        text=page.extract_text() or ''
                        if 'Route of Flight' in text:
                            sides.append('left')
                            self.assertEqual(page.page_number % 2,0)
                            self.assertIn('I certify that the entries in this logbook are true.',text)
                            self.assertIn('TEST Pilot',text)
                            self.assertIn(signature_hash,text)
                            self.assertEqual(len(page.images),1)
                        elif 'Remarks and Endorsements' in text:
                            sides.append('right')
                            self.assertEqual(page.page_number % 2,1)
                            for excluded in ('I certify','TEST Pilot','Signature Hash',signature_hash):
                                self.assertNotIn(excluded,text)
                            self.assertEqual(len(page.images),0)
                            self.assertIn('Powered by Direct2Logbook.com',text)
                            self.assertIn(str(page.page_number),text)
                        elif 'Simulator Sessions - Addendum' in text:
                            self.assertIn('I certify',text)
                    self.assertEqual(sides,['left','right','left','right'])

    @override_settings(DEBUG=True)
    def test_local_preview_limits_both_formats_to_latest_100_flights(self):
        from flights.models import Flight
        from pdf_output.pdf_generate_task import _build_pdf
        from pdf_output.training_rows import display_table
        Flight.objects.filter(user=self.user).delete()
        rows=Flight.objects.bulk_create([Flight(user=self.user,date=date(2026,11,30),duration='1.0',
            aircraft_type=self.aircraft,registration=self.tail,route='IAH-MCO',pilot_in_command=True)
            for _ in range(105)])
        with patch('pdf_output.traditional.traditional_logbook',return_value=[]) as traditional:
            _build_pdf(self.user,sections=['flights'],layout='traditional')
        chosen=traditional.call_args.args[0]
        self.assertEqual([row.pk for row in chosen],[row.pk for row in rows[-100:]])
        with patch('pdf_output.training_rows.display_table',wraps=display_table) as compact:
            _build_pdf(self.user,sections=['flights'],layout='standard')
        self.assertEqual(len(compact.call_args.args[1]),100)
        with override_settings(DEBUG=False),patch('pdf_output.traditional.traditional_logbook',return_value=[]) as full:
            _build_pdf(self.user,sections=['flights'],layout='traditional')
        self.assertEqual(len(full.call_args.args[0]),105)

    def test_actual_export_aligns_two_page_spread_without_simulator_time_or_color(self):
        from pdf_output.pdf_generate_task import _build_pdf
        data=_build_pdf(self.user,sections=['flights','remarks'],layout='traditional')
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages),3)
            self.assertEqual(pdf.pages[0].extract_text(),'')
            self.assertFalse(pdf.pages[0].images)
            text='\n'.join(page.extract_text() or '' for page in pdf.pages)
            self.assertIn('Route of Flight',text)
            self.assertIn('Remarks and Endorsements',text)
            self.assertNotIn('Flight Logbook - Spread',text)
            self.assertNotIn('TEST-SIM',text)
            self.assertNotIn('Flight Simulator',text)
            for number,page in enumerate(pdf.pages[1:],2):
                words=page.extract_words()
                brand=[word for word in words if word['text']=='Direct2Logbook.com' and word['top']>page.height-45]
                number_words=[word for word in words if word['text']==str(number) and word['top']>page.height-30]
                self.assertEqual(len(brand),1)
                self.assertEqual(len(number_words),1)
                self.assertAlmostEqual(brand[0]['x1'],number_words[0]['x1'],places=1)
                self.assertGreater(number_words[0]['top'],brand[0]['bottom'])
                brand_chars=[char for char in page.chars if brand[0]['x0']<=char['x0']<brand[0]['x1'] and abs(char['top']-brand[0]['top'])<1]
                self.assertTrue(brand_chars)
                self.assertTrue(all('Oblique' in char['fontname'] for char in brand_chars))
                for line in page.lines:
                    self.assertGreaterEqual(line['x0'],21)
                    self.assertLessEqual(line['x1'],771)
                for shape in page.rects:
                    color=shape.get('non_stroking_color')
                    if isinstance(color,(list,tuple)) and len(color)==3:
                        self.assertAlmostEqual(color[0],color[1])
                        self.assertAlmostEqual(color[1],color[2])
