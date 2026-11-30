#!/usr/bin/env bash
# One-time root configuration, after the reviewed master deployment. Never changes worker flags.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Run with sudo bash deploy/install-beat.sh'; exit 1; }
app=/home/blakepowell/app
python=/home/blakepowell/venv312/bin/python
cd "$app"
[[ $(git symbolic-ref --short HEAD) == master ]] || { echo 'Deploy master first.'; exit 1; }
zone=$(timedatectl show --property=Timezone --value)
case "$zone" in UTC|Etc/UTC|Etc/GMT) ;; *)
  echo 'Reviewed cron timing assumes UTC. Review the server timezone before migration.'; exit 1 ;;
esac
# Refuse embedded/other schedulers: stop and separately reconfigure them after review.
if grep -HE '^command=.*(celery.*[[:space:]]beat([[:space:]]|$)|[[:space:]](-B|--beat)([[:space:]]|$))' \
    /etc/supervisor/conf.d/*.conf | grep -v '/d2l-beat.conf:'; then
  echo 'Existing scheduler configuration found. Review it before installing dedicated Beat.'; exit 1
fi
running=$(pgrep -f '[c]elery.*([[:space:]]beat([[:space:]]|$)|[[:space:]](-B|--beat)([[:space:]]|$))' || true)
if [[ -n "$running" ]]; then
  expected=$(cat /home/blakepowell/deploy-state/beat.pid 2>/dev/null || true)
  if [[ ! -f /etc/supervisor/conf.d/d2l-beat.conf || -z "$expected" || "$running" != "$expected" ]]; then
    echo 'Another Beat process exists. Stop it before continuing.'; exit 1
  fi
fi
if [[ ! -f /etc/supervisor/conf.d/d2l-beat.conf ]]; then
  available=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
  [[ "$available" =~ ^[0-9]+$ && "$available" -ge 307200 ]] || {
    echo 'Less than 300 MiB RAM available. Cron preserved; review memory before adding services.'; exit 1;
  }
fi
sudo -u blakepowell "$python" manage.py check_database_schema
sudo -u blakepowell "$python" manage.py install_app_schedules
# The preview also verifies all 12 cron entries before any root configuration changes.
sudo -u blakepowell "$python" manage.py migrate_app_cron
install -d -m 700 -o blakepowell -g blakepowell /home/blakepowell/deploy-state
config=$(mktemp)
trap 'rm -f "$config"' EXIT
cat > "$config" <<'CONFIG'
[program:celery-maintenance]
directory=/home/blakepowell/app
command=/home/blakepowell/venv312/bin/celery -A logbook worker --hostname=maintenance@%%h --queues=maintenance --concurrency=1 --max-tasks-per-child=10 --without-gossip --without-mingle --loglevel=INFO
user=blakepowell
autostart=true
autorestart=true
startsecs=10
startretries=3
stopsignal=TERM
stopwaitsecs=1500
stopasgroup=false
killasgroup=true
redirect_stderr=true
stdout_logfile=/home/blakepowell/logs/celery-maintenance.log
stdout_logfile_maxbytes=5MB
stdout_logfile_backups=3

[program:celery-beat]
directory=/home/blakepowell/app
command=/usr/bin/flock --no-fork -n /home/blakepowell/deploy-state/beat.lock /home/blakepowell/venv312/bin/celery -A logbook beat -S operations.scheduler:MonitoredDatabaseScheduler --loglevel=INFO --pidfile=/home/blakepowell/deploy-state/beat.pid
user=blakepowell
autostart=true
autorestart=true
startsecs=10
startretries=3
stopsignal=TERM
stopwaitsecs=60
stopasgroup=true
killasgroup=true
redirect_stderr=true
stdout_logfile=/home/blakepowell/logs/celery-beat.log
stdout_logfile_maxbytes=5MB
stdout_logfile_backups=3
CONFIG
if [[ -f /etc/supervisor/conf.d/d2l-beat.conf ]]; then
  cmp -s "$config" /etc/supervisor/conf.d/d2l-beat.conf || { echo 'Existing Beat config differs; review before replacing.'; exit 1; }
else
  install -m 644 "$config" /etc/supervisor/conf.d/d2l-beat.conf
fi
cat > "$config" <<'SUDOERS'
blakepowell ALL=(root) NOPASSWD: /usr/bin/supervisorctl stop celery-beat, /usr/bin/supervisorctl start celery-beat, /usr/bin/supervisorctl status celery-beat, /usr/bin/supervisorctl stop celery-maintenance, /usr/bin/supervisorctl start celery-maintenance, /usr/bin/supervisorctl status celery-maintenance
SUDOERS
visudo -cf "$config"
install -m 440 "$config" /etc/sudoers.d/d2l-celery-beat
supervisorctl reread
supervisorctl update celery-maintenance celery-beat
for service in celery-maintenance celery-beat; do
  status=$(supervisorctl status "$service" || true)
  if [[ ! "$status" =~ (RUNNING|STARTING) ]]; then
    supervisorctl start "$service"
  fi
done
for attempt in {1..24}; do
  if curl --fail --silent --max-time 5 https://direct2logbook.com/health/background/ >/dev/null; then
    sudo -u blakepowell "$python" manage.py migrate_app_cron --apply
    supervisorctl status celery-maintenance celery-beat
    echo 'Beat active. App maintenance schedules are now managed in Django Admin.'
    exit 0
  fi
  sleep 5
done
echo 'Beat/worker health not ready. Cron was preserved; inspect services before retrying.' >&2
exit 1
