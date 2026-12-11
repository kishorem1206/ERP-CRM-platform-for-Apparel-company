#!/bin/bash
# Pre-deploy checks and rehearsal against a NEON BRANCH (a copy of production).
#
#   1. Neon console -> your project -> Branches -> Create branch from main
#      (e.g. "preflight-2026-12"). Copy that branch's connection string.
#   2. NEON_BRANCH_URL='postgresql://...branch...' deploy/preflight.sh check
#        read-only: duplicate emails, companies, role permission, migrations due
#   3. NEON_BRANCH_URL='postgresql://...branch...' deploy/preflight.sh rehearse
#        runs the deploy's migrations + seed ON THE BRANCH, prints what changed,
#        then loads each company's pages with row security off and on
#   4. Delete the branch afterwards (or keep a separate one as the backup).
#
# Runs inside the backend image (local docker compose), so it uses the exact
# code that would be deployed. The connection string is passed through the
# environment and never printed.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${NEON_BRANCH_URL:?Set NEON_BRANCH_URL to the Neon BRANCH connection string (never the production branch)}"
MODE="${1:-check}"
case "$MODE" in check|rehearse) ;; *) echo "usage: deploy/preflight.sh [check|rehearse]"; exit 2;; esac

if [ "$MODE" = rehearse ]; then
    HOST=$(python3 -c 'import sys,urllib.parse as u; print(u.urlsplit(sys.argv[1]).hostname)' "$NEON_BRANCH_URL")
    echo "This will run the migrations and the seed on: $HOST"
    read -r -p "Type that host again to confirm it is a BRANCH, not production: " PREFLIGHT_CONFIRM_HOST
    export PREFLIGHT_CONFIRM_HOST
fi

export DATABASE_URL="$NEON_BRANCH_URL"
docker compose run --rm --no-deps -T \
    -e DATABASE_URL -e PREFLIGHT_CONFIRM_HOST -e PYTHONPATH=/app \
    backend python scripts/preflight.py "$MODE"
