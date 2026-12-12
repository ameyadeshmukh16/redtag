#!/bin/sh
# Engine box: Postgres + Medusa v2 (pinned by package-lock.json), REST API on :9000.
# Usage: medusa_box.sh setup | start      (env comes from the box options set by deploy.py)
set -e
APP=/srv/redtag/engine/medusa/app

stop_matching() {  # pkill is not in the slim images; walk /proc instead
  for p in /proc/[0-9]*; do
    pid=${p#/proc/}
    [ "$pid" = "$$" ] && continue
    c=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
    for pat in "$@"; do
      case "$c" in *"$pat"*) kill "$pid" 2>/dev/null || true ;; esac
    done
  done
  sleep 2
}

pg_up() {
  PGV=$(ls /usr/lib/postgresql | sort -n | tail -1)
  pg_ctlcluster "$PGV" main start 2>/dev/null || true
}

case "$1" in
setup)
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq postgresql >/dev/null
  pg_up
  su postgres -c "psql -tc \"SELECT 1 FROM pg_roles WHERE rolname='medusa'\" | grep -q 1 || psql -c \"CREATE USER medusa WITH PASSWORD 'medusa' SUPERUSER\""
  su postgres -c "psql -tc \"SELECT 1 FROM pg_database WHERE datname='medusa'\" | grep -q 1 || createdb -O medusa medusa"
  cd "$APP" && npm ci --no-audit --no-fund --loglevel=error
  cd "$APP/apps/backend" && npx medusa db:migrate
  npx medusa user -e "$MEDUSA_ADMIN_EMAIL" -p "$MEDUSA_ADMIN_PASSWORD" || echo "admin user exists"
  node -p "require('$APP/node_modules/@medusajs/medusa/package.json').version" > /srv/medusa_version
  echo SETUP_DONE
  ;;
start)
  pg_up
  cd "$APP/apps/backend"
  stop_matching "medusa develop" "@medusajs/cli/cli.js"
  nohup npx medusa develop > /srv/medusa.log 2>&1 &
  NEW=$!
  for i in $(seq 1 90); do
    kill -0 "$NEW" 2>/dev/null || { echo "new server exited"; tail -30 /srv/medusa.log; exit 1; }
    if node -e "fetch('http://127.0.0.1:9000/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"; then echo START_DONE; exit 0; fi
    sleep 2
  done
  tail -30 /srv/medusa.log; exit 1
  ;;
esac
