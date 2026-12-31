#!/usr/bin/env bash
# One command: install, build, migrate, fetch engine weights, start all services.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { cp .env.example .env; echo "Edit .env with your real values, then run again."; exit 1; }
export NODE_ENV=production
npm ci --include=dev
set -a; source .env; set +a
npm run build
bash scripts/migrate-db.sh
bash scripts/install-engines-linux.sh
bash scripts/start-local-services.sh
