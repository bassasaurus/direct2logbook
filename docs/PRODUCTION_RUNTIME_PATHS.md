# Production runtime paths

The supported application environment is `/home/blakepowell/venv312`:

| Component | Executable |
| --- | --- |
| Django and scheduled commands | `/home/blakepowell/venv312/bin/python` |
| Gunicorn | `/home/blakepowell/venv312/bin/gunicorn` |
| Celery | `/home/blakepowell/venv312/bin/celery` |

`deploy/gunicorn_start` now defaults to that environment, matching
`deploy/production.sh` and the registry/airport cron examples. An explicit
`APP_VENV` remains available for a reviewed override. A missing executable stops
the launcher with a clear error instead of selecting another environment.
`D2L_APP_DIR` can override the normal `/home/blakepowell/app` directory.
Worker counts, worker type, socket, service names and schedules are unchanged.

Operational instructions for backups, disk monitoring, PDF/CSV reconciliation,
Stripe webhook checks and package updates use venv312. Only the historical
Python 3.12 migration/rollback procedure retains references to the old venv.

## Production verification and activation

The last crontab and Celery configuration supplied by the operator already used
venv312. A fresh read-only SSH check during this cleanup was refused because the
session could not authenticate; the current live configuration is not newly
verified. No production file or service was changed.

On the server, show only the interpreter paths used by Django cron commands:

```sh
crontab -l | awk '/manage.py/ {for(i=1;i<=NF;i++) if($i ~ /\/bin\/python/) print $i}'
grep -nE 'APP_VENV=|^exec ' /home/blakepowell/gunicorn_start
sudo supervisorctl status logbook celery
```

Supervisor was previously configured to execute
`/home/blakepowell/gunicorn_start`, outside the Git checkout. Updating the tracked
copy alone does not update that live launcher. After this branch is merged and
checked out on production, install the reviewed copy during deployment:

```sh
install -m 750 /home/blakepowell/app/deploy/gunicorn_start /home/blakepowell/gunicorn_start
APP_VENV=/home/blakepowell/venv312 /home/blakepowell/gunicorn_start --check-config
```

Then use the normal maintenance-window restart and health checks. Existing
correct cron entries do not need to be reinstalled. Do not remove the old
rollback environment as part of this change.

## Validation

Shell syntax validation and 29 targeted launcher, deployment and CI-selection
tests pass. Launcher tests execute a synthetic Gunicorn to verify the selected
environment, app directory, import path and argument forwarding; another test
ensures a missing configured runtime cannot fall back to an executable on PATH.
No server, broker, email delivery or production database is used by those tests.
