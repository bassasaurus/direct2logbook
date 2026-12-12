"""Public HTTP handlers keep their identities and URL contracts after splitting."""
from importlib import import_module
from django.test import SimpleTestCase
from django.urls import resolve, reverse


class ViewImportContractTests(SimpleTestCase):
    def test_all_flight_and_training_urls_keep_their_public_handlers(self):
        for app, public_module in (('flights', 'flights.views'),
                                   ('endorsement', 'endorsement.endorsement_views')):
            exports = import_module(public_module)
            for pattern in import_module(app + '.urls').urlpatterns:
                with self.subTest(app=app, route=pattern.name):
                    kwargs = {name: (1 if converter.__class__.__name__ == 'IntConverter'
                                    else 'jan' if name == 'month' else 'test-token')
                              for name, converter in pattern.pattern.converters.items()}
                    resolved = resolve(reverse(pattern.name, kwargs=kwargs))
                    callback = pattern.callback
                    self.assertIs(resolved.func, callback)
                    handler = getattr(callback, 'view_class', callback)
                    # Certificate progress already has its own independent view.
                    if hasattr(exports, handler.__name__):
                        self.assertIs(getattr(exports, handler.__name__), handler)
                    self.assertEqual(resolved.url_name, pattern.name)
                    for name, value in pattern.default_args.items():
                        self.assertEqual(resolved.kwargs[name], value)

    def test_compatibility_exports_are_the_actual_handlers_not_extra_wrappers(self):
        for module_name in ('flights.views', 'endorsement.endorsement_views'):
            public = import_module(module_name)
            for name in public.__all__:
                with self.subTest(module=module_name, name=name):
                    handler = getattr(public, name)
                    implementation = import_module(handler.__module__)
                    self.assertIs(handler, getattr(implementation, name))
