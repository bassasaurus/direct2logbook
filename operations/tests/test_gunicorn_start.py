"""Check launcher selection without starting a server or touching production."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from django.test import SimpleTestCase


SCRIPT = Path(__file__).resolve().parents[2] / 'deploy' / 'gunicorn_start'


class GunicornRuntimeTests(SimpleTestCase):
    def test_explicit_runtime_runs_from_app_directory_with_existing_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / 'app'
            app.mkdir()
            runtime = root / 'runtime with spaces'
            (runtime / 'bin').mkdir(parents=True)
            executable = runtime / 'bin' / 'gunicorn'
            executable.write_text('#!' + sys.executable + '\n' + '''
import json, os, sys
print(json.dumps({'argv': sys.argv, 'cwd': os.getcwd(),
                  'settings': os.environ['DJANGO_SETTINGS_MODULE'],
                  'pythonpath': os.environ['PYTHONPATH']}))
''')
            executable.chmod(0o700)
            result = subprocess.run(['bash', str(SCRIPT), '--check-config'], env={
                **os.environ, 'D2L_APP_DIR': str(app), 'APP_VENV': str(runtime),
                'PYTHONPATH': '/existing/import/path',
            }, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            launched = json.loads(result.stdout)
            self.assertEqual(Path(launched['argv'][0]), executable)
            self.assertEqual(Path(launched['cwd']), app.resolve())
            self.assertEqual(launched['settings'], 'logbook.settings')
            self.assertEqual(launched['pythonpath'], str(app) + os.pathsep + '/existing/import/path')
            self.assertEqual(launched['argv'][1], 'logbook.wsgi:application')
            self.assertIn('--workers', launched['argv'])
            self.assertEqual(launched['argv'][-1], '--check-config')

    def test_missing_runtime_fails_without_using_a_gunicorn_from_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gunicorn = root / 'gunicorn'
            gunicorn.write_text('#!/bin/sh\necho UNEXPECTED_FALLBACK\n')
            gunicorn.chmod(0o700)
            result = subprocess.run(['bash', str(SCRIPT)], env={
                **os.environ, 'D2L_APP_DIR': str(root), 'APP_VENV': str(root / 'missing'),
                'PATH': str(root) + os.pathsep + os.environ['PATH'],
            }, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Gunicorn is missing', result.stderr)
            self.assertNotIn('UNEXPECTED_FALLBACK', result.stdout)
