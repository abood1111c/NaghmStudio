#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ -f .env ]] || { echo "Create .env from .env.example first." >&2; exit 1; }
set -a; source .env; set +a
: "${SQL_HOST:?Set SQL_HOST in .env}"
: "${SQL_USER:?Set SQL_USER in .env}"
: "${SQL_PASSWORD:?Set SQL_PASSWORD in .env}"
: "${SQL_DB_NAME:?Set SQL_DB_NAME in .env}"
export PGPASSWORD="$SQL_PASSWORD"
psql -v ON_ERROR_STOP=1 -h "$SQL_HOST" -p "${SQL_PORT:-5432}" -U "$SQL_USER" -d "$SQL_DB_NAME" -f migrations/0001_naghm_production.sql
