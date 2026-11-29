from django.test import TestCase, override_settings
from csv_app.tests import test_row_corrections
from csv_app.tests.test_atomic_import import row, content
from csv_app.rows import stage_rows
from csv_app.forms import RowCorrectionForm
from django import forms


@override_settings(SECURE_SSL_REDIRECT=False)
class RowRoleTests(TestCase):
    setUp = test_row_corrections.CSVRowCorrectionTests.setUp
    upload = test_row_corrections.CSVRowCorrectionTests.upload
    url = test_row_corrections.CSVRowCorrectionTests.url
    post_data = test_row_corrections.CSVRowCorrectionTests.post_data

    def test_missing_role_is_a_checkbox_group_without_numeric_role_inputs_or_bulk_controls(self):
        response = self.upload([row(**{'5': '', '6': '', '7': '0'})])
        self.assertContains(response, 'Choose a Role')
        self.assertNotContains(response, 'Correct multiple rows')
        self.assertNotContains(response, 'Full Duration')
        form = response.context['row_form']
        self.assertIsInstance(form.fields['row_2_5'].widget, forms.HiddenInput)
        batch = response.context['batch']
        values = self.post_data(batch)
        values.update(roles_2='1', full_2_5='on')
        response = self.client.post(self.url(batch), values)
        self.assertTrue(response.context['preview_ready'])
        batch.refresh_from_db()
        self.assertEqual(batch.row_data['rows'][0]['values'][5], '1.5')
        self.assertEqual(batch.row_data['rows'][0]['values'][7], '0')
        self.assertEqual(batch.row_data['rows'][0]['original'][5], '')

    def test_unresolved_partial_hours_are_preserved_until_explicit_choice(self):
        batch = self.upload([row(**{'5': '.5'})]).context['batch']
        values = self.post_data(batch); values['roles_2'] = '1'
        response = self.client.post(self.url(batch), values)
        self.assertTrue(response.context['row_choice'])
        self.assertIn('pilot in command', response.context['row_form'].row_errors[2])
        batch.refresh_from_db()
        self.assertEqual(batch.row_data['rows'][0]['values'][5], '.5')
        values = self.post_data(batch); values.update(roles_2='1', full_2_5='on')
        response = self.client.post(self.url(batch), values)
        self.assertTrue(response.context['preview_ready'])

    def test_unchecking_a_recorded_role_clears_it_and_requires_an_applicable_role(self):
        batch = self.upload([row()]).context['batch']
        values = self.post_data(batch); values['roles_2'] = '1'
        response = self.client.post(self.url(batch), values)
        self.assertTrue(response.context['row_choice'])
        batch.refresh_from_db()
        self.assertEqual(batch.row_data['rows'][0]['values'][5], '0')
        self.assertIn('flight', response.context['row_form'].row_errors[2])

    def test_clear_partial_sic_then_explicitly_accept_pic_uses_only_pic(self):
        batch = self.upload([row(**{'4': '2.0', '5': '.5', '6': '1.5', '7': '0'})]).context['batch']
        values = self.post_data(batch)
        values.update(roles_2='1', full_2_5='on', clear_role='2:6')
        response = self.client.post(self.url(batch), values)
        self.assertTrue(response.context['preview_ready'])
        batch.refresh_from_db()
        self.assertEqual(batch.row_data['rows'][0]['values'][5:8], ['2.0','0','0'])
        self.assertEqual(batch.row_data['rows'][0]['original'][5:7], ['.5','1.5'])

    def test_legacy_boolean_roles_remain_selected_but_imported_partial_one_hour_does_not(self):
        data = stage_rows(content([row(**{'5':'1'})]))
        self.assertTrue(RowCorrectionForm(data_rows=data).fields['full_2_5'].initial)
        data['role_times'] = True
        self.assertFalse(RowCorrectionForm(data_rows=data).fields['full_2_5'].initial)

    def test_stale_bulk_form_cannot_erase_row_values(self):
        from copy import deepcopy
        batch = self.upload([row(**{'3':''})]).context['batch']
        before = deepcopy(batch.row_data)
        response = self.client.post(self.url(batch), {'bulk_action':'apply','bulk_token':'old'})
        self.assertEqual(response.status_code,400)
        batch.refresh_from_db()
        self.assertEqual(batch.row_data,before)

    def test_selecting_pic_clears_sic_and_selecting_sic_clears_pic_and_solo(self):
        for role, source in [(5, row(**{'5':'0','6':'1.5','16':'0'})),
                             (6, row(**{'5':'1.5','6':'0','16':'1.5'}))]:
            with self.subTest(role=role):
                batch = self.upload([source]).context['batch']
                values = self.post_data(batch); values.update(roles_2='1')
                values[f'full_2_{role}'] = 'on'
                response = self.client.post(self.url(batch), values)
                self.assertTrue(response.context['preview_ready'])
                batch.refresh_from_db(); saved = batch.row_data['rows'][0]['values']
                self.assertEqual(saved[5:7], ['1.5','0'] if role==5 else ['0','1.5'])
                if role==6: self.assertEqual(saved[16], '0')

    def test_solo_selects_pic_and_clears_sic_without_javascript(self):
        data=stage_rows(content([row(**{'5':'0','6':'1.5','16':'0'})]))
        values={f'row_2_{i}':value for i,value in enumerate(data['rows'][0]['values'])}
        values.update(roles_2='1',full_2_16='on')
        form=RowCorrectionForm(values,data_rows=data)
        self.assertTrue(form.is_valid(),form.errors)
        saved=form.corrected()['rows'][0]
        self.assertEqual([saved['values'][i] for i in (5,6,16)],['1.5','0','1.5'])
        self.assertEqual(saved['original'][6],'1.5')

    def test_conflicting_pic_and_sic_checkbox_submission_requires_correction(self):
        data=stage_rows(content([row()]))
        values={f'row_2_{i}':value for i,value in enumerate(data['rows'][0]['values'])}
        values.update(roles_2='1',full_2_5='on',full_2_6='on')
        form=RowCorrectionForm(values,data_rows=data)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['full_2_5'],['Choose PIC or SIC.'])

    def test_dual_cfi_and_solo_clear_conflicting_source_roles_and_preserve_originals(self):
        cases = [(15, {'6':'1.5','14':'1.5','16':'1.5'}, [6,14,16]),
                 (14, {'15':'1.5','16':'1.5'}, [15,16]),
                 (16, {'6':'1.5','14':'1.5','15':'1.5'}, [6,14,15])]
        for selected, source, cleared in cases:
            with self.subTest(role=selected):
                data=stage_rows(content([row(**source)]))
                values={f'row_2_{i}':value for i,value in enumerate(data['rows'][0]['values'])}
                values.update(roles_2='1');values[f'full_2_{selected}']='on'
                form=RowCorrectionForm(values,data_rows=data)
                self.assertTrue(form.is_valid(),form.errors)
                result=form.corrected()['rows'][0]
                for index in cleared:
                    self.assertEqual(result['values'][index],'0')
                    self.assertEqual(result['original'][index],'1.5')
                self.assertEqual(result['values'][selected],'1.5')
                if selected==16: self.assertEqual(result['values'][5],'1.5')

    def test_conflicting_training_role_checkbox_submissions_cannot_be_saved(self):
        for first,second in [(14,15),(14,16),(15,16)]:
            with self.subTest(roles=(first,second)):
                data=stage_rows(content([row()]))
                values={f'row_2_{i}':value for i,value in enumerate(data['rows'][0]['values'])}
                values.update(roles_2='1');values[f'full_2_{first}']='on';values[f'full_2_{second}']='on'
                form=RowCorrectionForm(values,data_rows=data)
                self.assertFalse(form.is_valid())
                self.assertIn('Choose',str(form.errors))

    def test_explicit_sic_with_dual_matches_selecting_sic_after_dual_in_flight_form(self):
        data=stage_rows(content([row(**{'5':'0','6':'1.5','15':'1.5'})]))
        values={f'row_2_{i}':value for i,value in enumerate(data['rows'][0]['values'])}
        values.update(roles_2='1',full_2_6='on',full_2_15='on')
        form=RowCorrectionForm(values,data_rows=data)
        self.assertTrue(form.is_valid(),form.errors)
        saved=form.corrected()['rows'][0]['values']
        self.assertEqual([saved[i] for i in (5,6,15)],['0','1.5','1.5'])
