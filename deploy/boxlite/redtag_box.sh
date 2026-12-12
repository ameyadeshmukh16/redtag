#!/bin/sh
# App box: RedTag API + UI on :8080, talking to the engine box over its public URL.
# Usage: redtag_box.sh setup | seed | start      (env comes from the box options set by deploy.py)
set -e
cd /srv/redtag
mkdir -p /srv/data

case "$1" in
setup)
  pip install -q --root-user-action=ignore -e . 2>&1 | tail -2
  echo SETUP_DONE
  ;;
seed)
  python engine/medusa/seed/seed.py > /srv/seed.log 2>&1 || { tail -30 /srv/seed.log; exit 1; }
  tail -3 /srv/seed.log
  echo SEED_DONE
  ;;
start)
  # non-secret runtime settings written by deploy.py (LLM model chain etc.); override the box env
  if [ -f /srv/runtime.env ]; then set -a; . /srv/runtime.env; set +a; fi
  pkill -f "uvicorn redtag.api.main" 2>/dev/null || true
  nohup python -m uvicorn redtag.api.main:app --host 0.0.0.0 --port 8080 > /srv/api.log 2>&1 &
  for i in $(seq 1 30); do
    if python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/api/health')" 2>/dev/null; then echo START_DONE; exit 0; fi
    sleep 1
  done
  tail -30 /srv/api.log; exit 1
  ;;
esac
