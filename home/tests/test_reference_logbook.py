"""A hand-calculated logbook, exercised through import, sync, web edit and PDF."""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
import uuid

import pdfplumber
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from csv_app.csv_import import csv_import
from csv_app.validation import HEADERS, OPTIONAL_HEADERS, parse_csv
from csv_app.tests.test_atomic_import import content
from csv_app.tests.airport_fixtures import seed_airports
from flights.models import Aircraft, TailNumber, Flight, AllTotal
from flights.tests.factories import with_part_91_default
from home.pilot_time import pilot_time_report
from home.passenger_currency import passenger_currency
from pdf_output import pdf_generate_task as pdf_module
from pdf_output import rendering as pdf_rendering


@override_settings(SECURE_SSL_REDIRECT=False)
class ReferenceLogbookTests(TestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('reference-pilot'))
        self.user.profile.free_access=True;self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        self.api=APIClient();self.api.force_authenticate(self.user)
        self.today=timezone.localdate();self.day=self.today-timedelta(days=5)
        self.aircraft={};self.tails={}
        for name,category,klass in [('C172','A','SEL'),('PA44','A','MEL'),('GLTEST','GL',''),
                                    ('R44','R','HELO'),('BALTEST','LTA','BALLOON'),('PLTEST','PL','')]:
            aircraft=Aircraft.objects.create(user=self.user,aircraft_type=name,aircraft_category=category,aircraft_class=klass)
            self.aircraft[name]=aircraft
            self.tails[name]=TailNumber.objects.create(user=self.user,aircraft=aircraft,registration='N'+name,is_91=True)

    def csv_row(self,name,duration,**changes):
        values={key:'0' for key in HEADERS}
        values.update({key:'' for key in OPTIONAL_HEADERS})
        values.update(date=self.day.isoformat(),aircraft=name,registration=str(self.tails[name]),route='IAH-MCO',duration=duration,remarks='TEST ONLY')
        values.update(changes)
        return [values[key] for key in HEADERS+OPTIONAL_HEADERS]

    def sync(self,**fields):
        name=fields.pop('aircraft_type')
        data={'date':self.day.strftime('%m/%d/%Y'),'aircraft_type':name,'registration':str(self.tails[name]),
              'route':'IAH-MCO','operating_rule':'91','approaches':[],**fields}
        operation={'operation_id':str(uuid.uuid4()),'action':'create','data':data}
        first=self.api.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(first.status_code,200,first.data)
        retry=self.api.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(retry.data,first.data)
        return first.data['flight']

    def seed(self):
        csv_import.run(SimpleNamespace(user=self.user),content([
            self.csv_row('C172','2.0',**{'pilot in command':'2.0','cross country':'2.0','night':'.8',
                'instrument':'.3','simulated instrument':'.2','day landing':'1','night landing':'3',
                'night full stops':'1','approaches':'2','approach types':'ILS:2','holding':'Yes','operating rules':'91'}),
            self.csv_row('PA44','1.5',**{'second in command':'1.5','cross country':'1.5','night':'.5',
                'instrument':'.2','night landing':'2','night full stops':'2','approaches':'1','approach types':'LPV:1','operating rules':'135'}),
        ],headers=HEADERS+OPTIONAL_HEADERS))
        self.sic=Flight.objects.get(user=self.user,aircraft_type=self.aircraft['PA44'])
        self.sync(aircraft_type='GLTEST',duration='.6',pilot_in_command=True,landings_day=1,launch_method='AEROTOW')
        self.sync(aircraft_type='R44',duration='1.0',pilot_in_command=True,instructor=True,landings_day=2,instrument='.1',simulated_instrument='.1')
        self.sync(aircraft_type='BALTEST',duration='.4',pilot_in_command=True,landings_day=1)
        self.sync(aircraft_type='PLTEST',duration='.9',pilot_in_command=True,landings_day=1)
        self.sync(aircraft_type='PA44',duration='2.5',simulator=True,registration='',route='',dual=True,
                  device_type='FFS',device_id='TEST-FFS',training_program='142',simulated_instrument='2.0')
        response=self.client.post(reverse('flight_create'),self.web_payload())
        self.assertEqual(response.status_code,302,getattr(response,'context',None))
        self.web=Flight.objects.get(user=self.user,remarks='TEST WEB')

    def web_payload(self):
        return {'date':(self.today-timedelta(days=2)).strftime('%m/%d/%Y'),
            'aircraft_type':self.aircraft['C172'].pk,'registration':self.tails['C172'].pk,
            'route':'IAH-MCO','duration':'1.1','pilot_in_command':True,'operating_rule':'91',
            'night':'.5','simulated_instrument':'.1','landings_night':2,'night_full_stop_count':2,'remarks':'TEST WEB',
            'approach_set-TOTAL_FORMS':1,'approach_set-INITIAL_FORMS':0,
            'approach_set-0-approach_type':'LPV','approach_set-0-number':2,
            'approach_set-0-runway':'01','approach_set-0-airport':'MCO',
            'holding_set-TOTAL_FORMS':1,'holding_set-INITIAL_FORMS':0,'holding_set-0-hold':True}

    def assert_outputs(self,expected):
        # This oracle is explicit arithmetic, independent of production aggregators.
        total=AllTotal.objects.get(user=self.user,total='All')
        for field,value in expected.items():
            self.assertEqual(getattr(total,field),Decimal(str(value)),field)
        report=pilot_time_report(self.user)
        category_total=sum(row['cells'][0]['value'] for row in report['rows'] if row['code'] in ('A','R','GL','LTA','PL'))
        self.assertEqual(category_total,Decimal(str(expected['total_time'])))
        self.assertEqual(sum(row['cells'][9]['value'] for row in report['rows'] if row['code'] in ('A','R','GL','LTA','PL')),
                         Decimal(str(expected['instrument']))+Decimal(str(expected['simulated_instrument'])))
        device=next(row for row in report['rows'] if row['code']=='FFS')
        self.assertEqual(device['cells'][0]['value'],Decimal('2.5'))
        self.assertEqual(device['cells'][9]['value'],Decimal('2.0'))
        launch=next(row for row in report['launches'] if row['code']=='GL')
        self.assertEqual((launch['flights'],launch['aerotow']),(1,1))
        web=self.client.get(reverse('home'));self.assertEqual(web.status_code,200)
        web_rows={row['code']:row for row in web.context['iacra_rows']}
        for row in report['rows']:
            self.assertEqual(web_rows[row['code']],row)
        mobile=self.api.get('/api/mobile/stats/');self.assertEqual(mobile.status_code,200)
        self.assertEqual(mobile.data['iacra'],report)
        exported=self.client.get(reverse('csv_download'));self.assertEqual(exported.status_code,200)
        rows,_=parse_csv(exported.content.decode())
        self.assertEqual(sum(row['duration'] for row in rows if not row['simulator']),Decimal(str(expected['total_time'])))
        tables=[];wrapper=pdf_rendering.PageWidthTable
        def capture(table):
            tables.append(table._cellvalues)
            return wrapper(table)
        with patch.object(pdf_rendering,'PageWidthTable',side_effect=capture):
            data=pdf_module._build_pdf(self.user)
        with pdfplumber.open(BytesIO(data)) as pdf:
            self.assertGreater(len(pdf.pages),0)
            self.assertIn('TEST-FFS','\n'.join(page.extract_text() or '' for page in pdf.pages))
        summary=next(table for table in tables if table[0][0]=='Cat/Class')
        all_row=next(row for row in summary if row[0]=='All')
        fields=('total_time','pilot_in_command','second_in_command','cross_country','instructor','dual','solo',
                'instrument','night','simulated_instrument','simulator','landings_day','landings_night')
        for index,field in enumerate(fields,1):
            self.assertEqual(Decimal(all_row[index]),Decimal(str(expected[field])),field)

    def test_reference_totals_survive_import_sync_retry_web_edit_delete_and_exports(self):
        self.seed()
        expected=dict(total_time='7.5',pilot_in_command='6.0',second_in_command='1.5',cross_country='3.5',
            instructor='1.0',dual=0,solo=0,instrument='.6',night='1.8',simulated_instrument='.4',
            simulator='2.5',landings_day=6,landings_night=7)
        self.assertEqual(Flight.objects.filter(user=self.user).count(),8)
        self.assert_outputs(expected)
        status=next(row for row in passenger_currency(self.user,today=self.today)['categories'] if row['label']=='ASEL')
        self.assertEqual(status['night']['count'],3)
        self.assertTrue(status['night']['current'])
        self.assertEqual(status['night']['valid_through'],self.day+timedelta(days=90))
        payload=self.web_payload();payload.update(duration='1.4',night='.6')
        payload.update({'approach_set-INITIAL_FORMS':1,'approach_set-0-id':self.web.approach_set.get().pk,
            'holding_set-INITIAL_FORMS':1,'holding_set-0-id':self.web.holding_set.get().pk})
        response=self.client.post(reverse('flight_update',args=[self.web.pk]),payload)
        self.assertEqual(response.status_code,302,getattr(response,'context',None))
        expected.update(total_time='7.8',pilot_in_command='6.3',night='1.9');self.assert_outputs(expected)
        from api.revisions import flight_revision
        operation={'operation_id':str(uuid.uuid4()),'action':'delete','flight_id':self.sic.pk,'base_revision':flight_revision(self.sic)}
        response=self.api.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.api.post('/api/mobile/flight-sync/',operation,format='json').data,response.data)
        expected.update(total_time='6.3',second_in_command=0,cross_country='2.0',instrument='.4',night='1.4',landings_night=5)
        self.assert_outputs(expected)
