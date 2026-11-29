from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from flights.airport_identifiers import identifier_pairs,pack_identifiers,validate_identifiers
from flights.models import MapData


class AirportIdentifierTests(SimpleTestCase):
    def test_typed_roles_are_preserved_even_when_the_code_is_shared(self):
        pairs={('IAH','iata'),('IAH','faa'),('KIAH','icao'),('\\N','legacy')}
        packed=pack_identifiers(pairs)
        validate_identifiers(packed)
        self.assertEqual(identifier_pairs(packed),pairs)
        self.assertEqual(packed['iata'],['IAH'])

    def test_invalid_structures_and_duplicates_have_field_errors(self):
        for value in ([],None,'IAH',{'faa':'IAH'},{'faa':[3]},{'faa':['IAH','IAH']}):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                validate_identifiers(value)
            with self.subTest(model=value),self.assertRaises(ValidationError) as error:
                MapData(identifiers=value).clean()
            self.assertIn('identifiers',error.exception.message_dict)

    def test_default_is_an_independent_empty_mapping(self):
        first=MapData();second=MapData()
        first.identifiers['faa']=['1G3']
        self.assertEqual(second.identifiers,{})
