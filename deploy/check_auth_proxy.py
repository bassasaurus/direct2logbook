"""Read-only preflight for production's Nginx -> private Gunicorn boundary."""
import glob
import os
from pathlib import Path
import re


def check(nginx_root, gunicorn_start, trusted_proxy_count):
    if trusted_proxy_count != 1:
        raise RuntimeError('Production login protection requires the reviewed single-proxy configuration.')
    base = Path(nginx_root)
    pending = [base / 'nginx.conf']
    seen, headers = set(), []
    while pending:
        path = pending.pop().resolve()
        if path in seen:
            continue
        seen.add(path)
        if len(seen) > 1000:
            raise RuntimeError('Unexpected Nginx include tree; review before deployment.')
        text = re.sub(r'#[^\n]*', '', path.read_text())
        headers.extend(re.findall(r'proxy_set_header\s+X-Forwarded-For\s+([^;]+);', text, re.I))
        for pattern in re.findall(r'\binclude\s+([^;]+);', text):
            pattern = pattern.strip().strip('"\'')
            if '$' in pattern:
                raise RuntimeError('Dynamic Nginx includes require manual proxy review.')
            matches = glob.glob(str(base / pattern))
            if not matches and not glob.has_magic(pattern):
                raise RuntimeError('Nginx include could not be read.')
            pending.extend(Path(match) for match in matches)
    if not headers or any(value.strip().strip('"\'') != '$proxy_add_x_forwarded_for' for value in headers):
        raise RuntimeError('Nginx must append its peer to X-Forwarded-For in every proxy location.')
    launcher = Path(gunicorn_start).read_text()
    binds = re.findall(r'--bind[=\s]+([^\s\\]+)', launcher)
    if not binds or any(not value.strip('"\'').startswith('unix:') for value in binds):
        raise RuntimeError('Gunicorn must use only the private Unix socket before trusting forwarded client addresses.')


if __name__ == '__main__':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'logbook.settings')
    from django.conf import settings
    check('/etc/nginx', '/home/blakepowell/gunicorn_start', settings.ALLAUTH_TRUSTED_PROXY_COUNT)
    print('Login proxy preflight passed: Nginx appends client IP; Gunicorn uses a private socket.')
