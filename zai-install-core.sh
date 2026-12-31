#!/usr/bin/env bash
# One-command installer for Naghm Studio on a z.ai-hosted Linux GPU server.
# z.ai is the host only: all inference remains on the project's local core engines.
set -Eeuo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

fail() { printf 'ERROR: %s\n' "$1" >&2; exit 1; }
[[ "$(uname -s)" == "Linux" ]] || fail "This production installer requires Linux."
[[ "$(uname -m)" == "x86_64" ]] || fail "Only x86_64 is validated by this release."
(( EUID != 0 )) || fail "Run as a dedicated non-root service user, not root."
[[ -f .env ]] || fail "Create .env from .env.example and fill in real credentials first."
chmod 600 .env
set -a
# .env is an operator-maintained shell-style configuration file; never accept uploads as input here.
source .env
set +a

valid_secret() {
  local name="$1" value="${!1:-}"
  [[ ${#value} -ge 32 ]] || fail "$name must contain at least 32 characters."
  [[ "$value" != *replace-* && "$value" != *your-* ]] || fail "$name still contains a template placeholder."
}
valid_secret NAGHM_INTERNAL_TOKEN
valid_secret STREAM_SIGNING_SECRET
[[ "$NAGHM_INTERNAL_TOKEN" != "$STREAM_SIGNING_SECRET" ]] || fail "Internal and stream secrets must be different values."
[[ -n "${SQL_PASSWORD:-}" && "$SQL_PASSWORD" != *replace-* && ${#SQL_PASSWORD} -ge 16 ]] || fail "Set a real SQL_PASSWORD of at least 16 characters."
for key in SQL_HOST SQL_USER SQL_DB_NAME FIREBASE_PROJECT_ID VITE_FIREBASE_API_KEY VITE_FIREBASE_AUTH_DOMAIN VITE_FIREBASE_PROJECT_ID VITE_FIREBASE_APP_ID; do
  value="${!key:-}"
  [[ -n "$value" && "$value" != *your-* && "$value" != *replace-* ]] || fail "$key is missing or still a placeholder."
done
[[ "$FIREBASE_PROJECT_ID" == "$VITE_FIREBASE_PROJECT_ID" ]] || fail "FIREBASE_PROJECT_ID and VITE_FIREBASE_PROJECT_ID must refer to the same Firebase project."
if [[ -n "${FIREBASE_PRIVATE_KEY:-}" || -n "${FIREBASE_CLIENT_EMAIL:-}" ]]; then
  [[ -n "${FIREBASE_PROJECT_ID:-}" && -n "${FIREBASE_CLIENT_EMAIL:-}" && "${FIREBASE_PRIVATE_KEY:-}" == *BEGIN\ PRIVATE\ KEY* ]] || fail "Server Firebase credentials are incomplete; provide the full service-account fields or configure ADC for the service user."
else
  [[ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" && -r "$GOOGLE_APPLICATION_CREDENTIALS" ]] || fail "Provide Firebase Admin credentials or a readable GOOGLE_APPLICATION_CREDENTIALS file."
fi
[[ -n "${NAGHM_TRAINING_ADMIN_EMAILS:-}" && "$NAGHM_TRAINING_ADMIN_EMAILS" != *your-* && "$NAGHM_TRAINING_ADMIN_EMAILS" == *@* ]] || fail "Set NAGHM_TRAINING_ADMIN_EMAILS to at least one verified operator email so the training controls are usable."

python_check="$(command -v python3.11 || true)"
[[ -n "$python_check" ]] || fail "Python 3.11 is required for project checks."
python3.11 - <<'PY'
import json, os, sys
from urllib.parse import urlparse
root = os.getcwd()
allowed = {"127.0.0.1", "localhost", "::1"}
for key in ("ACESTEP_URL", "MUSIC_WORKER_URL"):
    raw = os.environ.get(key, "")
    parsed = urlparse(raw)
    if parsed.scheme != "http" or parsed.hostname not in allowed:
        raise SystemExit(f"{key} must be an HTTP loopback URL; cloud inference endpoints are not permitted: {raw!r}")
model = os.environ.get("ACESTEP_MODEL", "acestep-v15-xl-sft")
config = os.environ.get("ACESTEP_CONFIG_PATH", model)
if model != config:
    raise SystemExit("ACESTEP_MODEL and ACESTEP_CONFIG_PATH must be identical.")
allowed_models = {"acestep-v15-turbo", "acestep-v15-base", "acestep-v15-sft", "acestep-v15-xl-turbo", "acestep-v15-xl-base", "acestep-v15-xl-sft"}
if model not in allowed_models:
    raise SystemExit(f"Unsupported ACE-Step model selection: {model!r}")
catalog = json.load(open(os.path.join(root, "engines", "catalog.json"), encoding="utf-8"))
ids = [item["id"] for item in catalog.get("engines", []) if item.get("status") == "integrated"]
expected = {"ace-step-1.5", "heartmula-oss-3b", "audio-separator-bs-roformer"}
if len(ids) != 3 or set(ids) != expected:
    raise SystemExit(f"Active engine catalog does not exactly match the three project core engines: {ids}")
print("Project scope verified: ACE-Step + HeartMuLa + BS-RoFormer only; local inference endpoints only.")
PY

printf '\n[1/6] Checking z.ai-hosted Linux/CUDA deployment host...\n'
bash scripts/check-deployment-host.sh
printf '\n[2/6] Installing locked web dependencies and building production UI...\n'
if [[ -s package-lock.json ]]; then
  npm ci --no-audit --no-fund --engine-strict
else
  # First installation creates the lockfile. A second clean install proves that
  # the generated lock is reproducible and that every package passes engine-strict.
  npm install --no-audit --no-fund --engine-strict
  [[ -s package-lock.json ]] || fail "npm did not generate package-lock.json."
  npm ci --no-audit --no-fund --engine-strict
fi
npm run build
[[ -s dist/index.html ]] || fail "Vite did not produce dist/index.html."
printf '\n[3/6] Installing only the three declared local core engines and model checkpoints...\n'
bash scripts/install-engines-linux.sh
printf '\n[4/6] Verifying pinned source/model/dependency lock files...\n'
python3.11 scripts/verify-engine-lock.py
printf '\n[5/6] Applying PostgreSQL schema migrations...\n'
npm run db:migrate
printf '\n[6/6] Securing persistent runtime directories...\n'
mkdir -p storage/audio storage/stems storage/uploads storage/acceptance-tests logs data/training models
chmod 700 storage storage/audio storage/stems storage/uploads storage/acceptance-tests logs data data/training models engines
cat > logs/zai-install-receipt.txt <<RECEIPT
Naghm Studio install completed: $(date -u +%Y-%m-%dT%H:%M:%SZ)
Host role: z.ai hosting only
Inference endpoints: local loopback only
Core engines: ACE-Step 1.5; HeartMuLa OSS 3B + HeartCodec; BS-RoFormer
Frontend: production build present
Engine locks: verified
Database migrations: completed
This receipt does not certify a listening-quality test, Gulf dialect accuracy, or a completed custom LoRA training run.
RECEIPT
chmod 600 logs/zai-install-receipt.txt
cat <<'DONE'

INSTALLATION STAGES COMPLETED.
Next, in a dedicated terminal on this same z.ai server:
  bash scripts/start-local-services.sh

In a second terminal after startup:
  bash scripts/check-local-readiness.sh
  bash scripts/acceptance-generate.sh

For actual ACE-Step adaptation, sign in with an operator email listed in
NAGHM_TRAINING_ADMIN_EMAILS, import a rights-cleared recording ZIP in Training,
run Tensor Preprocessing, then Start LoRA Training. HeartMuLa and BS-RoFormer
are inference-only in this project release.
DONE
