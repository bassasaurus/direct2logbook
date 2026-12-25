from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import json
from unittest.mock import patch

import pdfplumber
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from flights.models import Aircraft, Flight, Imported, TailNumber
from flights.tests.factories import with_part_91_default
from pdf_output.export_data import prepare_export
from pdf_output.markers import validate_config, resolve_markers
from pdf_output.models import PDFRequest, LogbookMarkerPreferences
from pdf_output.rendering import render_pdf


@override_settings(SECURE_SSL_REDIRECT=False, DEBUG=False)
class LogbookMarkerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = with_part_91_default(get_user_model().objects.create_user('markers', first_name='TEST ONLY', last_name='Markers'))
        cls.other = with_part_91_default(get_user_model().objects.create_user('other-markers'))
        cls.aircraft = Aircraft.objects.create(user=cls.user, aircraft_type='TESTJET', aircraft_category='A', aircraft_class='MEL', turbine=True)
        cls.piston = Aircraft.objects.create(user=cls.user, aircraft_type='TESTPROP', aircraft_category='A', aircraft_class='SEL', piston=True)
        cls.foreign = Aircraft.objects.create(user=cls.other, aircraft_type='PRIVATE', aircraft_category='A', aircraft_class='SEL', piston=True)
        cls.tail = TailNumber.objects.create(user=cls.user, aircraft=cls.aircraft, registration='TESTJET')
        cls.foreign_tail = TailNumber.objects.create(user=cls.other, aircraft=cls.foreign, registration='PRIVATE')
        cls.flights = Flight.objects.bulk_create([Flight(user=cls.user, aircraft_type=cls.aircraft, registration=cls.tail,
            date=date(2026,1,1) + timedelta(days=i), route='IAH-AUS', duration='2.0', pilot_in_command=(i != 1), second_in_command=(i == 1)) for i in range(25)])
        cls.foreign_flight = Flight.objects.create(user=cls.other, aircraft_type=cls.foreign, registration=cls.foreign_tail, date=date(2026,1,1), route='IAH-AUS', duration='1.0', pilot_in_command=True)
        cls.sim = Flight.objects.create(user=cls.user, aircraft_type=cls.aircraft, date=date(2025,1,1), duration='10.0', simulator=True,
            device_type='FFS', device_id='TEST-SIM', dual=True)
        cls.balance = Imported.objects.create(user=cls.user, aircraft_type=cls.aircraft, total_time='100', pilot_in_command='80', second_in_command='20')

    def config(self, **values):
        return dict(enabled=True, **values)

    def rule(self, hours='103', **values):
        return dict({'hours':hours, 'metric':'total_time'}, **values)

    def check(self, index=0, category='initial_passed', label='Private Pilot Practical Test'):
        return dict(flight_id=self.flights[index].pk, category=category, label=label)

    def test_total_time_crossing_includes_previous_totals_and_excludes_simulators(self):
        plan = resolve_markers(self.user, self.config(rules=[self.rule()]))
        self.assertEqual(plan.entries[0]['flight_id'], self.flights[1].pk)
        self.assertEqual(plan.entries[0]['label'], '103.0 hr Total Time')

    def test_turbine_pic_intersection_uses_pic_balance_not_all_turbine_time(self):
        config = self.config(rules=[self.rule('83', engine='turbine', role='pilot_in_command')])
        self.assertEqual(resolve_markers(self.user, config).entries[0]['flight_id'], self.flights[2].pk)

    def test_exact_threshold_and_multiple_rules_keep_decimal_precision(self):
        rules = [self.rule('102'), self.rule('104'), dict(hours='86', metric='pilot_in_command')]
        # Build the third rule separately to avoid duplicate keyword arguments.
        rules[2] = dict(hours='86', metric='pilot_in_command')
        plan = resolve_markers(self.user, self.config(rules=rules))
        self.assertEqual([row['flight_id'] for row in plan.entries], [self.flights[0].pk, self.flights[1].pk, self.flights[3].pk])
        self.assertEqual([row['rule_index'] for row in plan.entries], [0, 1, 2])

    def test_threshold_before_dated_records_warns_without_misattribution(self):
        plan = resolve_markers(self.user, self.config(rules=[self.rule('50')]))
        self.assertFalse(plan.entries)
        self.assertIn('Previous Aircraft Totals', plan.warnings[0])

    def test_not_reached_and_aircraft_without_flights_have_explanations(self):
        plan = resolve_markers(self.user, self.config(rules=[self.rule('1000')], first_aircraft=[self.piston.pk]))
        self.assertEqual(len(plan.warnings), 2)
        self.assertFalse(plan.entries)

    def test_first_flight_uses_earliest_dated_aircraft_flight_and_warns_about_prior_time(self):
        plan = resolve_markers(self.user, self.config(first_aircraft=[self.aircraft.pk]))
        self.assertEqual(plan.entries[0]['flight_id'], self.flights[0].pk)
        self.assertIn('first dated flight', plan.warnings[0])

    def test_only_user_confirmed_initial_and_failed_checks_are_included(self):
        checks = [self.check(0), self.check(1, 'initial_failed'), self.check(2, 'other_failed')]
        plan = resolve_markers(self.user, self.config(primary=True, failed=False, checkrides=checks))
        self.assertEqual(len(plan.entries), 2)
        self.assertIn('Failed', plan.entries[1]['label'])
        plan = resolve_markers(self.user, self.config(primary=False, failed=True, checkrides=checks))
        self.assertEqual([item['flight_id'] for item in plan.entries], [self.flights[1].pk, self.flights[2].pk])
        with self.assertRaises(ValidationError):
            validate_config(self.config(checkrides=[self.check(category='recurrent_passed')]), self.user)

    def test_unselected_markers_and_custom_labels_are_preserved(self):
        cfg = self.config(checkrides=[self.check()], excluded=[f'checkride:{self.flights[0].pk}'], labels={f'checkride:{self.flights[0].pk}':'My Private Checkride'})
        entry = resolve_markers(self.user, cfg).entries[0]
        self.assertFalse(entry['included'])
        self.assertEqual(entry['label'], 'My Private Checkride')

    def test_milestone_identity_survives_reordering_rules(self):
        rules = [self.rule('102'), self.rule('104')]
        first = resolve_markers(self.user, self.config(rules=rules))
        second = resolve_markers(self.user, self.config(rules=list(reversed(rules))))
        self.assertEqual({row['flight_id']:row['key'] for row in first.entries}, {row['flight_id']:row['key'] for row in second.entries})

    def test_rejects_foreign_aircraft_flights_simulators_and_invalid_thresholds(self):
        invalid = [self.config(first_aircraft=[self.foreign.pk]), self.config(rules=[self.rule(aircraft_id=self.foreign.pk)]),
            self.config(checkrides=[dict(self.check(), flight_id=self.foreign_flight.pk)]),
            self.config(checkrides=[dict(self.check(), flight_id=self.sim.pk)]),
            *[self.config(rules=[self.rule(value)]) for value in ['0','-1','NaN','Infinity','1.23','10000000']],
            self.config(rules=[self.rule('10',metric='night',role='pilot_in_command')]),
            self.config(rules=[dict(hours='1',metric='unknown')]), self.config(first_aircraft=['1'])]
        for cfg in invalid:
            with self.subTest(cfg=cfg), self.assertRaises(ValidationError):
                validate_config(cfg,self.user)

    def test_endpoints_only_expose_signed_in_users_records(self):
        url = reverse('pdf_marker_choices')
        self.assertEqual(self.client.get(url).status_code,302)
        self.client.force_login(self.user)
        data = self.client.get(url).json()
        self.assertNotIn(self.foreign.pk,[item['id'] for item in data['aircraft']])
        self.assertNotIn(self.foreign_flight.pk,[item['id'] for item in data['flights']])
        result = self.client.get(url,{'q':self.flights[5].logbook_number}).json()
        self.assertIn(self.flights[5].pk,[item['id'] for item in result['flights']])

    def test_preview_does_not_save_preferences_or_queue_pdf(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('pdf_marker_preview'),{'markers':json.dumps(self.config(rules=[self.rule()]))})
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(response.json()['entries'][0]['flight_id'],self.flights[1].pk)
        self.assertEqual(response.json()['entries'][0]['rule_index'],0)
        self.assertFalse(PDFRequest.objects.exists())
        self.assertFalse(LogbookMarkerPreferences.objects.exists())
        response=self.client.post(reverse('pdf_marker_preview'),{'markers':json.dumps(self.config(first_aircraft=[self.foreign.pk]))})
        self.assertEqual(response.status_code,400)

    @patch('pdf_output.views.pdf_generate.apply_async')
    def test_request_snapshots_markers_and_remembers_only_when_requested(self, queue):
        self.client.force_login(self.user)
        cfg = self.config(rules=[self.rule()])
        response=self.client.post(reverse('pdf',args=[self.user.pk]),{'sections_present':'1','markers':json.dumps(cfg),'remember_markers':'on'})
        self.assertEqual(response.status_code,202,response.content)
        self.assertEqual(PDFRequest.objects.get().markers['rules'][0]['hours'],'103')
        self.assertEqual(LogbookMarkerPreferences.objects.get(user=self.user).config,PDFRequest.objects.get().markers)
        queue.assert_called_once()
        PDFRequest.objects.all().delete()
        self.client.post(reverse('pdf',args=[self.user.pk]),{'sections_present':'1','markers':'{}'})
        self.assertTrue(LogbookMarkerPreferences.objects.get(user=self.user).config['enabled'])

    def test_both_layouts_put_labels_beside_matching_rows_with_page_links_and_no_queries(self):
        cfg=self.config(checkrides=[self.check(0),self.check(20,label='<Private & Instrument>')], rules=[self.rule('104')])
        for layout in ('standard','traditional'):
            with self.subTest(layout=layout):
                data=prepare_export(self.user,include_training=True,sections=['flights'],layout=layout,markers=cfg)
                with self.assertNumQueries(0):
                    result=render_pdf(data)
                with pdfplumber.open(BytesIO(result)) as pdf:
                    text='\n'.join(page.extract_text() or '' for page in pdf.pages)
                    self.assertIn('Logbook Markers',text)
                    self.assertIn('<Private & Instrument>',text)
                    outlines=list(pdf.doc.get_outlines())
                    self.assertEqual(len(outlines),3)
                    from pdfminer.pdftypes import resolve1
                    page_numbers = {page.page_obj.pageid:index+1 for index,page in enumerate(pdf.pages)}
                    destinations = [page_numbers[resolve1(outline[2])[0].objid] for outline in outlines]
                    for ordinal, (label, destination) in enumerate(zip([outline[1] for outline in outlines], destinations), 1):
                        page = pdf.pages[destination-1]
                        rotated = [char for char in page.chars if not char['upright']]
                        self.assertTrue(rotated)
                        # Each vertical label stays on one unwrapped baseline.
                        columns = {}
                        for char in rotated:
                            columns.setdefault(round(char['x0'], 1), []).append(char)
                        text_columns = [''.join(char['text'] for char in sorted(chars, key=lambda char: -char['top'])) for chars in columns.values()]
                        self.assertTrue(any(label in text for text in text_columns), (label, text_columns))
                        circles=[curve for curve in page.curves if abs(curve['width']-10)<.1 and abs(curve['height']-10)<.1]
                        def circle_text(circle):
                            return ''.join(char['text'] for char in page.chars if char['upright'] and circle['x0']<=char['x0'] and char['x1']<=circle['x1'] and circle['top']<=char['top'] and char['bottom']<=circle['bottom'])
                        number_circle=next(circle for circle in circles if circle_text(circle)==str(ordinal))
                        arrow = next(curve for curve in page.curves if abs(curve['height'] - 8) < .1 and abs(curve['width'] - 7) < .1)
                        self.assertTrue(arrow['fill'])
                        self.assertLessEqual(len(arrow['pts']),4)
                        boxes = [curve for curve in page.curves if abs(curve['width']-12)<.1 and curve['height']>20]
                        self.assertTrue(any(abs(arrow['x1']-box['x0']-.5)<.1 for box in boxes))
                        self.assertTrue(any(abs(number_circle['x0']-box['x0']-1)<.1 and abs(number_circle['top']-box['bottom']-2)<.1 for box in boxes))
                        # No leader lines may be drawn in the marker margin.
                        self.assertFalse(any(curve['x0']>page.width-86.4 and curve['stroke'] and not curve['fill'] for curve in page.curves))
                        self.assertEqual(arrow['non_stroking_color'], (0, 0, 0))
                        if layout == 'standard':
                            line_words = [word for word in page.extract_words() if word.get('upright',True)]
                        else:
                            line_words = pdf.pages[destination-2].extract_words()
                        if label == 'Private Pilot Practical Test':
                            date_word = next(word for word in line_words if word['text'] == 'Jan')
                            self.assertLess(abs((arrow['top'] + arrow['bottom']) / 2 - (date_word['top'] + date_word['bottom']) / 2), 8)
                    index_page=next(page for page in pdf.pages if 'Logbook Markers' in (page.extract_text() or ''))
                    self.assertEqual(len(index_page.annots),3)

    @override_settings(DEBUG=True)
    def test_preview_limit_omits_markers_outside_export_with_a_note(self):
        # The sample contains all 25 here; a custom sample limit verifies filtering.
        from pdf_output import export_data
        cfg=self.config(checkrides=[self.check(20)])
        with patch.object(export_data,'select_flights',return_value=self.flights[:2]):
            data=prepare_export(self.user,include_training=True,sections=['flights'],markers=cfg)
        self.assertFalse(data.markers)
        self.assertIn('outside the flights',data.marker_warnings[0])

    def test_preview_requires_csrf_and_malformed_options_never_queue(self):
        from django.test import Client
        client=Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('pdf_marker_preview'),{'markers':'{}'}).status_code,403)
        self.client.force_login(self.user)
        with patch('pdf_output.views.pdf_generate.apply_async') as queue:
            response=self.client.post(reverse('pdf',args=[self.user.pk]),{'markers':json.dumps(self.config(first_aircraft=[self.foreign.pk]))})
            self.assertEqual(response.status_code,400)
            self.assertFalse(PDFRequest.objects.exists())
            queue.assert_not_called()

    @patch('pdf_output.pdf_generate_task._build_pdf',return_value=b'%PDF-test')
    @patch('pdf_output.pdf_generate_task.EmailMessage')
    def test_background_generation_uses_request_marker_snapshot(self, email, render):
        from pdf_output.pdf_generate_task import pdf_generate
        email.return_value.send.return_value=1
        cfg=validate_config(self.config(rules=[self.rule()]),self.user)
        job=PDFRequest.objects.create(user=self.user,task_id='test-marker-snapshot',sections=['flights'],markers=cfg)
        pdf_generate.push_request(id=job.task_id,retries=0)
        try:
            pdf_generate.run(self.user.pk,request_id=str(job.pk))
        finally:
            pdf_generate.pop_request()
        self.assertEqual(render.call_args.kwargs,{'sections':['flights'],'markers':cfg})
        job.refresh_from_db()
        self.assertEqual(job.status,PDFRequest.Status.SENT)

    def test_vertical_labels_do_not_increase_row_heights(self):
        from dataclasses import replace
        config=self.config(checkrides=[self.check(0),self.check(1,label='Instrument Rating Practical Test')])
        for layout in ('standard','traditional'):
            data=prepare_export(self.user,include_training=True,sections=['flights'],layout=layout,markers=config)
            with pdfplumber.open(BytesIO(render_pdf(data))) as marked, pdfplumber.open(BytesIO(render_pdf(replace(data,markers=())))) as plain:
                marked_page=next(page for page in marked.pages if 'TESTJET' in (page.extract_text() or ''))
                plain_page=next(page for page in plain.pages if 'TESTJET' in (page.extract_text() or ''))
                def baselines(page):
                    return sorted({round(line['top'],2) for line in page.lines if line['x0']<100 and line['width']>100})
                marked_lines, plain_lines = baselines(marked_page), baselines(plain_page)
                # The reserved margin may scale the table down slightly; no row
                # may grow to fit the vertical callout text.
                marked_height = max(b-a for a,b in zip(marked_lines,marked_lines[1:]))
                plain_height = max(b-a for a,b in zip(plain_lines,plain_lines[1:]))
                self.assertLessEqual(marked_height,plain_height + .02,layout)
                # Every label stays outside the table in the reserved margin.
                for page in marked.pages:
                    for char in page.chars:
                        if not char['upright']:
                            self.assertGreater(char['x0'],page.width - 86.4)

    def test_individual_certificate_markers_need_no_signature_or_test_result(self):
        from endorsement.models import Endorsement, InstructorTestResult
        names=['private','instrument','commercial','multi_engine','cfi']
        config=self.config(certificates=[{'certificate':name,'flight_id':self.flights[index].pk} for index,name in enumerate(names)])
        plan=resolve_markers(self.user,config)
        self.assertEqual([item['label'] for item in plan.entries],['Private','Instrument','Commercial','Multi Engine','CFI'])
        self.assertEqual([item['flight_id'] for item in plan.entries],[row.pk for row in self.flights[:5]])
        self.assertFalse(Endorsement.objects.exists())
        self.assertFalse(InstructorTestResult.objects.exists())
        self.client.force_login(self.user)
        response=self.client.post(reverse('pdf_marker_preview'),{'markers':json.dumps(config)})
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(len(response.json()['entries']),5)

    def test_certificate_selection_validates_names_flights_and_ownership(self):
        cases=[
            [{'certificate':'unknown','flight_id':self.flights[0].pk}],
            [{'certificate':'private','flight_id':self.foreign_flight.pk}],
            [{'certificate':'cfi','flight_id':self.sim.pk}],
            [{'certificate':'private','flight_id':None}],
            [{'certificate':'private','flight_id':self.flights[0].pk}]*2,
        ]
        for certificates in cases:
            with self.subTest(certificates=certificates),self.assertRaises(ValidationError):
                validate_config(self.config(certificates=certificates),self.user)

    def test_multiple_certificate_markers_can_share_one_flight(self):
        config=self.config(certificates=[{'certificate':name,'flight_id':self.flights[0].pk} for name in ('commercial','multi_engine','cfi')])
        for layout in ('standard','traditional'):
            data=prepare_export(self.user,sections=['flights'],layout=layout,markers=config)
            self.assertEqual(len(data.markers),3)
            with pdfplumber.open(BytesIO(render_pdf(data))) as pdf:
                self.assertEqual(len(list(pdf.doc.get_outlines())),3)
                # Shared-flight markers use one attached label rather than collide.
                triangles=[curve for page in pdf.pages for curve in page.curves if abs(curve['width']-7)<.1 and abs(curve['height']-8)<.1 and curve['fill']]
                self.assertEqual(len(triangles),1)
                circles=[curve for page in pdf.pages for curve in page.curves if curve['fill'] and abs(curve['width']-10)<.1 and abs(curve['height']-10)<.1]
                self.assertEqual(len(circles),3)

    def test_date_picker_finds_older_flights_and_does_not_mix_saved_dates(self):
        self.client.force_login(self.user)
        Flight.objects.bulk_create([Flight(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2026,11,1),route='IAH-AUS',duration='1.0',pilot_in_command=True) for _ in range(55)])
        LogbookMarkerPreferences.objects.create(user=self.user,config=self.config(certificates=[{'certificate':'cfi','flight_id':self.flights[20].pk}]))
        for value in ['2026-01-01','Jan 1, 2026','01/01/2026']:
            response=self.client.get(reverse('pdf_marker_choices'),{'date':value})
            self.assertEqual(response.status_code,200,response.content)
            self.assertEqual([item['id'] for item in response.json()['flights']],[self.flights[0].pk])
            self.assertEqual(response.json()['flights'][0]['date'],'2026-01-01')
            self.assertIn(' · 01-01-2026 · ', response.json()['flights'][0]['label'])
            self.assertNotIn('2026-01-01', response.json()['flights'][0]['label'])
        # A selected date returns all matching flights, rather than the recent-50 cap.
        response=self.client.get(reverse('pdf_marker_choices'),{'date':'Nov 1, 2026'})
        self.assertEqual(len(response.json()['flights']),55)

    def test_date_picker_returns_empty_days_and_rejects_invalid_dates(self):
        self.client.force_login(self.user)
        for value in ['2026-02-30','not a date']:
            self.assertEqual(self.client.get(reverse('pdf_marker_choices'),{'date':value}).status_code,400)
        for value in ['2025-01-01','2026-02-01']:
            response=self.client.get(reverse('pdf_marker_choices'),{'date':value})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['flights'],[])

    def test_saved_marker_preferences_are_inspectable_but_readonly_in_admin(self):
        from django.contrib import admin
        from operations.admin_utils import ReadOnlyRecordAdmin
        view = admin.site._registry[LogbookMarkerPreferences]
        self.assertIsInstance(view, ReadOnlyRecordAdmin)
        self.assertFalse(view.has_add_permission(None))
        self.assertFalse(view.has_change_permission(None))
        self.assertFalse(view.has_delete_permission(None))
        self.assertIsNone(view.actions)
        item = LogbookMarkerPreferences.objects.create(user=self.user, config=self.config())
        self.user.is_staff = self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('admin:pdf_output_logbookmarkerpreferences_changelist')).status_code, 200)
        url = reverse('admin:pdf_output_logbookmarkerpreferences_change', args=[item.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'config':'{}'}).status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.config, self.config())

    def test_custom_flight_marker_uses_user_label_without_checkride_requirements(self):
        cfg=self.config(primary=False,failed=False,checkrides=[self.check(3,'custom','First Flight With Family')])
        plan=resolve_markers(self.user,cfg)
        self.assertEqual(len(plan.entries),1)
        self.assertEqual(plan.entries[0]['label'],'First Flight With Family')
        self.assertEqual(plan.entries[0]['flight_id'],self.flights[3].pk)
        with self.assertRaises(ValidationError):
            validate_config(self.config(checkrides=[dict(self.check(category='custom'),flight_id=self.foreign_flight.pk)]),self.user)

    def test_overlapping_labels_keep_attached_pointers_without_connector_lines(self):
        from types import SimpleNamespace
        from reportlab.pdfgen.canvas import Canvas
        from pdf_output.marker_rendering import MarkerNavigation, MARKER_MARGIN
        stream=BytesIO()
        canvas=Canvas(stream,pagesize=(612,792))
        navigation=MarkerNavigation(())
        navigation.pages[1]=[({'flight_id':1,'ordinal':1,'label':'First Flight With Family'},350),
                             ({'flight_id':2,'ordinal':2,'label':'Memorable Cross-Country'},330)]
        events=[]
        original_line,original_box=canvas.line,canvas.roundRect
        def line(*args,**kwargs):
            events.append('connector')
            return original_line(*args,**kwargs)
        def box(*args,**kwargs):
            events.append('box')
            return original_box(*args,**kwargs)
        with patch.object(canvas,'line',side_effect=line),patch.object(canvas,'roundRect',side_effect=box):
            navigation.draw_page(canvas,SimpleNamespace(pagesize=(612,792),rightMargin=MARKER_MARGIN))
        canvas.showPage(); canvas.save()
        self.assertEqual(events,['box','box'])
        with pdfplumber.open(BytesIO(stream.getvalue())) as pdf:
            page=pdf.pages[0]
            arrows=[curve for curve in page.curves if curve['fill'] and abs(curve['width']-7)<.1 and abs(curve['height']-8)<.1]
            self.assertEqual(len(arrows),2)
            self.assertAlmostEqual(arrows[1]['x0']-arrows[0]['x0'],22)
            self.assertEqual([round(792-(arrow['top']+arrow['bottom'])/2) for arrow in arrows],[350,330])
            self.assertEqual(page.lines,[])
            boxes=[curve for curve in page.curves if abs(curve['width']-12)<.1 and curve['height']>20]
            self.assertEqual(len(boxes),2)
            for arrow,box in zip(arrows,boxes):
                self.assertAlmostEqual(arrow['x1'],box['x0']+.5)

    def test_marker_numbers_follow_included_index_entries(self):
        from pdf_output.marker_rendering import MarkerNavigation
        entries=[{'key':str(index),'flight_id':index,'label':'Marker '+str(index),'included':index in (2,4)} for index in range(1,5)]
        navigation=MarkerNavigation(entries)
        self.assertEqual([(entry['label'],entry['ordinal']) for entry in navigation.entries],[('Marker 2',1),('Marker 4',2)])
