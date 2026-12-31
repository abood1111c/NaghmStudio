#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Remove only generated runtime/test artefacts. Keep source, tests, fixtures,
# migrations, documentation, model manifests, and the preserved UI assets.
rm -rf \
  .test-worker-data \
  .test-worker-models \
  .test-worker-audio \
  .test-worker-stems
rm -f \
  services/music-worker/data/jobs.sqlite3 \
  services/music-worker/data/jobs.sqlite3-wal \
  services/music-worker/data/jobs.sqlite3-shm

# Python and pytest caches can be created outside the worker directory too.
find . -path './ui-preserved' -prune -o \
  -type d \( -name '__pycache__' -o -name '.pytest_cache' -o -name '.mypy_cache' \) \
  -prune -exec rm -rf {} +
find . -path './ui-preserved' -prune -o \
  -type f \( -name '*.pyc' -o -name '*.pyo' \) -exec rm -f {} +

printf 'Release workspace cleaned. Runtime database will be recreated by the worker on startup.\n'
