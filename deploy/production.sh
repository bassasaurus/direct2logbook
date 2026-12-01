#!/usr/bin/env bash
# Called over SSH by the manually dispatched production workflow.
set -euo pipefail
umask 077

revision="${1:-}"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected an exact 40-character Git commit SHA.' >&2; exit 2; }

app_dir="${D2L_APP_DIR:-/home/blakepowell/app}"
app_python="${D2L_APP_PYTHON:-/home/blakepowell/venv312/bin/python}"
uv_bin="${D2L_UV_BIN:-/home/blakepowell/python-upgrade-tools/bin/uv}"
state_dir="${D2L_DEPLOY_STATE_DIR:-/home/blakepowell/deploy-state}"
health_url="${D2L_HEALTH_URL:-https://direct2logbook.com/accounts/login/}"

mkdir -p "$state_dir"
chmod 700 "$state_dir"
exec 9>"$state_dir/deploy.lock"
flock -n 9 || { echo 'Another deployment is running.' >&2; exit 1; }

cd "$app_dir"
[[ -x "$app_python" && -x "$uv_bin" ]] || { echo 'Application Python or deployment uv is missing.' >&2; exit 1; }
[[ "$("$uv_bin" --version)" == 'uv 0.13.6'* ]] || { echo 'Deployment requires uv 0.13.6 in python-upgrade-tools.' >&2; exit 1; }
[[ "$(git symbolic-ref --short HEAD)" == master ]] || { echo 'Production checkout must be on master.' >&2; exit 1; }
git diff --quiet
git diff --cached --quiet
[[ -z "$(git ls-files --others --exclude-standard)" ]] || { echo 'Untracked files must be reviewed before deployment.' >&2; exit 1; }
git fetch origin master
[[ "$(git rev-parse origin/master)" == "$revision" ]] || { echo 'Master advanced; run a new deployment for its latest commit.' >&2; exit 1; }
git merge-base --is-ancestor HEAD "$revision"
previous="$(git rev-parse HEAD)"
printf 'previous=%s\ntarget=%s\n' "$previous" "$revision" > "$state_dir/last-attempt"

# Fail before changing services if client identity could collapse into one budget.
git show "$revision:deploy/check_auth_proxy.py" | "$app_python" -
git show "$revision:deploy/preflight_data.py" | "$app_python" -

# No runtime mutation until a fresh, off-server backup passes verification.
"$app_python" manage.py backup_database

[[ ! -f "${D2L_BEAT_CONFIG:-/etc/supervisor/conf.d/d2l-beat.conf}" ]] || {
  echo 'Beat is configured. Review schedule ownership before deploying cron monitoring.' >&2; exit 1;
}
stopped=false
on_exit() {
  result=$?
  if (( result != 0 )); then
    echo "Deployment failed. Previous revision: $previous. Inspect logs and $state_dir/last-attempt." >&2
    if [[ "$stopped" == true ]]; then
      sudo -n /usr/bin/supervisorctl stop logbook celery || true
      echo 'Services are stopped. Repair or perform a reviewed rollback before starting them.' >&2
    fi
  fi
}
trap on_exit EXIT

# A short maintenance window avoids serving code against changing dependencies/schema.
stopped=true
sudo -n /usr/bin/supervisorctl stop logbook celery
git merge --ff-only "$revision"
"$uv_bin" pip sync --python "$app_python" requirements.txt
"$uv_bin" pip check --python "$app_python"
"$app_python" -m pip check
"$app_python" manage.py configure_signature_encryption --create-key
"$app_python" manage.py check
"$app_python" manage.py migrate --plan
"$app_python" manage.py migrate --noinput
"$app_python" manage.py check_database_schema
"$app_python" manage.py check_private_profile_fields
"$app_python" manage.py install_registry_cron
"$app_python" manage.py encrypt_signatures --apply
"$app_python" manage.py collectstatic --noinput
# Supervisor invokes this external launcher; changing its tracked copy is insufficient.
launcher="${D2L_GUNICORN_START:-/home/blakepowell/gunicorn_start}"
install -m 750 "$app_dir/deploy/gunicorn_start" "$launcher"
APP_VENV="$(dirname "$(dirname "$app_python")")" D2L_APP_DIR="$app_dir" "$launcher" --check-config
sudo -n /usr/bin/supervisorctl start logbook celery
status="$(sudo -n /usr/bin/supervisorctl status logbook celery)"
printf '%s\n' "$status"
[[ "$status" =~ logbook[[:space:]]+RUNNING && "$status" =~ celery[[:space:]]+RUNNING ]]
curl --fail --silent --show-error --location --max-time 15 --retry 4 \
  --retry-delay 3 --retry-connrefused --retry-all-errors "$health_url" > /dev/null
stopped=false
# Monitoring setup must never leave a healthy website stopped if a crontab needs review.
"$app_python" manage.py install_cron_monitoring --apply
printf 'previous=%s\ndeployed=%s\n' "$previous" "$revision" > "$state_dir/last-success"
echo "Deployment healthy: $revision"
