from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from flights.models import Aircraft, TailNumber
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class RelatedRecordModalTests(TestCase):
    def setUp(self):
        self.user=with_part_91_default(get_user_model().objects.create_user('modal-owner'))
        self.user.profile.free_access=True;self.user.profile.save()
        self.client.force_login(self.user)
        self.aircraft=Aircraft.objects.create(user=self.user,aircraft_type='C172',aircraft_category='A',aircraft_class='SEL',piston=True,small=True)

    def test_tailnumber_pages_do_not_reintroduce_retired_setup_popup(self):
        tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='NTEST')
        for url in (reverse('tailnumber_list'), reverse('tailnumber_detail', args=[tail.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'new_user_modal')

    def test_same_origin_modal_returns_created_aircraft_once_and_preserves_regular_redirect(self):
        data={'aircraft_type':'TESTMODAL','aircraft_category':'A','aircraft_class':'SEL','engine':'piston','weight_category':'small'}
        response=self.client.post(reverse('aircraft_create')+'?record_modal=1',data)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['X-Frame-Options'],'SAMEORIGIN')
        self.assertEqual(response.context['created_record']['kind'],'aircraft')
        self.assertEqual(Aircraft.objects.filter(user=self.user,aircraft_type='TESTMODAL').count(),1)
        response=self.client.post(reverse('aircraft_create'),{**data,'aircraft_type':'TESTNORMAL'})
        self.assertEqual(response.status_code,302)

    def test_tailnumber_modal_prefills_owned_aircraft_and_returns_selection(self):
        url=reverse('tailnumber_create')+f'?record_modal=1&aircraft={self.aircraft.pk}'
        response=self.client.get(url)
        self.assertEqual(response.context['form']['aircraft'].value(),self.aircraft.pk)
        response=self.client.post(url,{'aircraft':self.aircraft.pk,'registration':'NMODAL'})
        self.assertEqual(response.status_code,200)
        record=response.context['created_record']
        self.assertEqual((record['kind'],record['aircraft']),('tailnumber',self.aircraft.pk))
        self.assertEqual(TailNumber.objects.filter(user=self.user,registration='NMODAL').count(),1)

    def test_invalid_or_unowned_data_stays_in_modal_and_csrf_is_required(self):
        response=self.client.post(reverse('aircraft_create')+'?record_modal=1',{})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.context['form'].errors)
        self.assertTrue(response.context['record_modal'])
        other=get_user_model().objects.create_user('modal-other')
        foreign=Aircraft.objects.create(user=other,aircraft_type='FOREIGN')
        response=self.client.post(reverse('tailnumber_create')+'?record_modal=1',{'aircraft':foreign.pk,'registration':'NFOREIGN'})
        self.assertTrue(response.context['form'].errors)
        self.assertFalse(TailNumber.objects.filter(registration='NFOREIGN').exists())
        strict=Client(enforce_csrf_checks=True);strict.force_login(self.user)
        self.assertEqual(strict.post(reverse('aircraft_create')+'?record_modal=1',{}).status_code,403)
