from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import SimpleTestCase
from deploy.check_auth_proxy import check


class AuthProxyPreflightTests(SimpleTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'sites-enabled').mkdir()
        (self.root / 'nginx.conf').write_text('http { include sites-enabled/*; }')
        self.site = self.root / 'sites-enabled' / 'app'
        self.site.write_text('proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;')
        self.launcher = self.root / 'gunicorn_start'
        self.launcher.write_text('exec gunicorn --bind=unix:/home/blakepowell/run/gunicorn.sock')

    def test_reviewed_proxy_boundary(self):
        check(self.root, self.launcher, 1)

    def test_unsafe_missing_or_overridden_forwarding_is_rejected(self):
        for source in ['', 'proxy_set_header X-Forwarded-For $http_x_forwarded_for;',
                       'proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header X-Forwarded-For $remote_addr;']:
            self.site.write_text(source)
            with self.assertRaises(RuntimeError):
                check(self.root, self.launcher, 1)

    def test_public_listener_and_different_proxy_chain_are_rejected(self):
        with self.assertRaises(RuntimeError):
            check(self.root, self.launcher, 0)
        self.launcher.write_text('exec gunicorn --bind=0.0.0.0:8000')
        with self.assertRaises(RuntimeError):
            check(self.root, self.launcher, 1)
