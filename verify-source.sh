#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

printf '\n[1/6] Validate shell scripts...\n'
while IFS= read -r -d '' script; do
  bash -n "$script"
done < <(find scripts -maxdepth 1 -type f -name '*.sh' -print0)

printf '\n[2/6] Validate project JSON files...\n'
python_bin="${PYTHON_BIN:-}"
if [[ -z "$python_bin" ]]; then
  for candidate in python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then python_bin="$candidate"; break; fi
  done
fi
[[ -n "$python_bin" ]] || { echo 'Python 3 is required.' >&2; exit 1; }
"$python_bin" - <<'PY'
import json
from pathlib import Path
files = [Path('package.json'), Path('tsconfig.json'), Path('metadata.json'), Path('engines/catalog.json')]
for path in files:
    json.loads(path.read_text(encoding='utf-8'))
    print(f'PASS {path}')
PY

printf '\n[3/6] Compile Python source without writing bytecode into the project...\n'
export PYTHONPYCACHEPREFIX="${TMPDIR:-/tmp}/naghm-python-cache-${UID:-0}"
"$python_bin" -m compileall -q services/music-worker/app scripts

printf '\n[4/6] Verify localization dictionaries and UI references...\n'
node scripts/check-localization.mjs

printf '\n[5/6] Verify API authentication and privileged-upload middleware order...\n'
node scripts/check-server-security.mjs

printf '\n[6/6] Run music-worker tests...\n'
"$python_bin" -m pytest -q services/music-worker/tests

printf '\nSource verification completed. This does not replace TypeScript typecheck, Vite build, or GPU model acceptance.\n'
