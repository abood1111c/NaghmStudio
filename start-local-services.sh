#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ -f .env ]] || { echo "Create .env from .env.example and configure secrets first." >&2; exit 1; }
set -a; source .env; set +a
INTERNAL_TOKEN_VALUE="${NAGHM_INTERNAL_TOKEN:-}"
STREAM_SECRET_VALUE="${STREAM_SIGNING_SECRET:-}"
[[ ${#INTERNAL_TOKEN_VALUE} -ge 32 ]] || { echo "NAGHM_INTERNAL_TOKEN must contain at least 32 characters." >&2; exit 1; }
[[ ${#STREAM_SECRET_VALUE} -ge 32 ]] || { echo "STREAM_SIGNING_SECRET must contain at least 32 characters." >&2; exit 1; }
: "${SQL_HOST:?Set SQL_HOST in .env}"
: "${SQL_USER:?Set SQL_USER in .env}"
: "${SQL_PASSWORD:?Set SQL_PASSWORD in .env}"
: "${SQL_DB_NAME:?Set SQL_DB_NAME in .env}"
command -v psql >/dev/null 2>&1 || { echo "PostgreSQL client psql is required before production startup." >&2; exit 1; }
DB_TABLE_COUNT="$(PGPASSWORD="$SQL_PASSWORD" psql -v ON_ERROR_STOP=1 -h "$SQL_HOST" -p "${SQL_PORT:-5432}" -U "$SQL_USER" -d "$SQL_DB_NAME" -Atc "SELECT count(*) FROM (VALUES ('public.users'), ('public.songs'), ('public.daily_song_usage'), ('public.stem_jobs'), ('public.audio_files')) AS required(name) WHERE to_regclass(name) IS NOT NULL;")"
[[ "$DB_TABLE_COUNT" == "5" ]] || { echo "Database is reachable but its Naghm production migration is incomplete. Run npm run db:migrate." >&2; exit 1; }
[[ -x "$ROOT/node_modules/.bin/tsx" ]] || { echo "Node dependencies are missing. Run npm install first." >&2; exit 1; }
if [[ "${NODE_ENV:-production}" == "production" && ! -f "$ROOT/dist/index.html" ]]; then
  echo "Production build is missing. Run npm run build first." >&2
  exit 1
fi
ACESTEP_CONFIG_PATH="${ACESTEP_CONFIG_PATH:-${ACESTEP_MODEL:-acestep-v15-xl-sft}}"
ACESTEP_MODEL="${ACESTEP_MODEL:-$ACESTEP_CONFIG_PATH}"
ACESTEP_LM_MODEL_PATH="${ACESTEP_LM_MODEL_PATH:-acestep-5Hz-lm-1.7B}"
[[ "$ACESTEP_CONFIG_PATH" == "$ACESTEP_MODEL" ]] || { echo "ACESTEP_MODEL and ACESTEP_CONFIG_PATH must match." >&2; exit 1; }
ACE_CHECKPOINTS="$ROOT/models/music/acestep/checkpoints"
for model_dir in "$ACE_CHECKPOINTS/$ACESTEP_CONFIG_PATH" "$ACE_CHECKPOINTS/$ACESTEP_LM_MODEL_PATH"; do
  [[ -d "$model_dir" ]] || { echo "Required ACE-Step checkpoint directory is missing: $model_dir. Run scripts/install-engines-linux.sh." >&2; exit 1; }
  find "$model_dir" -type f \( -name '*.safetensors' -o -name '*.ckpt' -o -name '*.bin' \) -size +1M -print -quit | grep -q . || { echo "No model weights found in $model_dir." >&2; exit 1; }
done
WORKER_PY="$ROOT/services/music-worker/.venv/bin/python"
ACE_PY="$ROOT/engines/ACE-Step-1.5/.venv/bin/python"
HEARTMULA_PY="$ROOT/engines/heartlib/.venv/bin/python"
for python_bin in "$WORKER_PY" "$ACE_PY" "$HEARTMULA_PY"; do
  [[ -x "$python_bin" ]] || { echo "Required engine Python environment is missing: $python_bin. Run scripts/install-engines-linux.sh." >&2; exit 1; }
done

if ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "NVIDIA driver is unavailable; the core engines require local CUDA. z.ai is hosting only." >&2
  exit 1
fi
GPU_VRAM_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | sort -nr | head -1 | tr -d ' ')"
[[ "$GPU_VRAM_MIB" =~ ^[0-9]+$ ]] && (( GPU_VRAM_MIB >= 16384 )) || { echo "At least 16 GiB visible GPU VRAM is required by Naghm's training gate." >&2; exit 1; }

require_cuda() {
  local label="$1" python_bin="$2"
  if ! "$python_bin" - <<'PY'
import sys
try:
    import torch
    print(f"PyTorch={torch.__version__}; CUDA build={torch.version.cuda}; CUDA available={torch.cuda.is_available()}")
    if not torch.cuda.is_available():
        raise SystemExit(2)
except Exception as exc:
    print(f"CUDA check failed: {exc}", file=sys.stderr)
    raise SystemExit(3)
PY
  then
    echo "$label environment cannot access CUDA; refusing partial production startup." >&2
    exit 1
  fi
}
require_cuda "ACE-Step" "$ACE_PY"
require_cuda "HeartMuLa" "$HEARTMULA_PY"
require_cuda "BS-RoFormer worker" "$WORKER_PY"

HEART_CHECKPOINTS="$ROOT/models/music/heartmula/ckpt"
for model_dir in "$HEART_CHECKPOINTS/HeartMuLa-oss-3B" "$HEART_CHECKPOINTS/HeartCodec-oss"; do
  [[ -d "$model_dir" ]] || { echo "Required HeartMuLa checkpoint folder is missing: $model_dir" >&2; exit 1; }
  find "$model_dir" -type f \( -name '*.safetensors' -o -name '*.bin' -o -name '*.pt' \) -size +1M -print -quit | grep -q . || { echo "No real HeartMuLa model weights found under $model_dir." >&2; exit 1; }
done
BS_CHECKPOINT="$ROOT/models/music/separator/model_bs_roformer_ep_317_sdr_12.9755.ckpt"
[[ -s "$BS_CHECKPOINT" ]] || { echo "Required BS-RoFormer checkpoint is missing: $BS_CHECKPOINT" >&2; exit 1; }
"$ROOT/scripts/verify-engine-lock.py" || { echo "Engine/checkpoint lock verification failed; refusing startup." >&2; exit 1; }
mkdir -p logs models/huggingface
for service in web-api music-worker acestep-api; do
  pidfile="$ROOT/logs/$service.pid"
  [[ -f "$pidfile" ]] || continue
  old_pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [[ "$old_pid" =~ ^[0-9]+$ ]] && kill -0 "$old_pid" 2>/dev/null; then
    echo "$service appears to be running already (PID $old_pid). Stop the existing stack before starting a second copy." >&2
    exit 1
  fi
  rm -f "$pidfile"
done

cleanup_services_on_exit() {
  local status=$?
  trap - EXIT
  "$ROOT/scripts/stop-local-services.sh" || true
  exit "$status"
}
trap cleanup_services_on_exit EXIT

# Keep model downloads on this server's filesystem; inference endpoints stay loopback-only.
export HF_HOME="$ROOT/models/huggingface"
export HUGGINGFACE_HUB_CACHE="$HF_HOME/hub"
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_OFFLINE=1
export ACESTEP_CHECKPOINTS_DIR="$ROOT/models/music/acestep/checkpoints"
export HEARTMULA_REPO="$ROOT/engines/heartlib"
export HEARTMULA_PYTHON="$HEARTMULA_PY"
export HEARTMULA_CHECKPOINTS="$ROOT/models/music/heartmula/ckpt"
export SEPARATOR_MODEL_DIR="$ROOT/models/music/separator"
export ACESTEP_REPO="$ROOT/engines/ACE-Step-1.5"
export ACESTEP_PYTHON="$ROOT/engines/ACE-Step-1.5/.venv/bin/python"
export ACESTEP_LM_MODEL_PATH="${ACESTEP_LM_MODEL_PATH:-acestep-5Hz-lm-1.7B}"
export ACESTEP_DOWNLOAD_SOURCE=huggingface
export ACESTEP_INIT_LLM="${ACESTEP_INIT_LLM:-auto}"
export ACESTEP_CONFIG_PATH="${ACESTEP_CONFIG_PATH:-${ACESTEP_MODEL:-acestep-v15-xl-sft}}"
export ACESTEP_MODEL="${ACESTEP_MODEL:-$ACESTEP_CONFIG_PATH}"
if [[ "$ACESTEP_MODEL" != "$ACESTEP_CONFIG_PATH" ]]; then echo "ACESTEP_MODEL and ACESTEP_CONFIG_PATH must match." >&2; exit 1; fi
export ACESTEP_SERVICE_MANAGED=1
export ACESTEP_API_HOST=127.0.0.1
export ACESTEP_API_PORT=8001
export ACESTEP_API_PID_FILE="$ROOT/logs/acestep-api.pid"
export ACESTEP_API_LOG_FILE="$ROOT/logs/acestep-api.log"
export ACESTEP_API_KEY="${ACESTEP_API_KEY:-}"
export ACESTEP_INIT_SERVICE=true
export ACESTEP_OFFLOAD_TO_CPU="${ACESTEP_OFFLOAD_TO_CPU:-true}"
export ACESTEP_CHECK_UPDATE=false

# Start the worker first: it marks interrupted training runs and terminates only verified training process groups.
(cd "$ROOT/services/music-worker" && exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8100) >>"$ROOT/logs/music-worker.log" 2>&1 &
WORKER_PID=$!
echo "$WORKER_PID" > "$ROOT/logs/music-worker.pid"
WORKER_READY=0
for _ in {1..60}; do
  if curl --fail --silent http://127.0.0.1:8100/health >/dev/null; then WORKER_READY=1; break; fi
  kill -0 "$WORKER_PID" 2>/dev/null || break
  sleep 1
done
if [[ "$WORKER_READY" != "1" ]]; then
  echo "Music worker did not pass /health. Review logs/music-worker.log." >&2
  exit 1
fi

ACE_REPO="$ROOT/engines/ACE-Step-1.5"
if [[ -d "$ACE_REPO/.git" ]]; then
  command -v setsid >/dev/null 2>&1 || { echo "setsid is required to manage ACE-Step as an isolated process group." >&2; exit 1; }
  # A dedicated session/process group lets the training controller stop only this project's ACE-Step service.
  (cd "$ACE_REPO" && exec setsid uv run acestep-api --host "$ACESTEP_API_HOST" --port "$ACESTEP_API_PORT" \
    --config_path "$ACESTEP_CONFIG_PATH" --init_service true) >>"$ACESTEP_API_LOG_FILE" 2>&1 &
  ACE_PID=$!
  echo "$ACE_PID" > "$ACESTEP_API_PID_FILE"
else
  echo "ACE-Step checkout is missing; refusing to start the web application." >&2
  exit 1
fi

# Wait for the configured model, not merely a listening TCP port, before exposing the web UI.
ACE_READY=0
for attempt in {1..180}; do
  if curl --fail --silent http://127.0.0.1:8001/health >/dev/null; then
    if curl --fail --silent http://127.0.0.1:8001/v1/models | python3.11 -c '
import json,sys
expected=sys.argv[1]
p=json.load(sys.stdin)
r=p.get("data",p.get("models",[])) if isinstance(p,dict) else p
if isinstance(r,dict): r=r.get("models",r.get("data",[]))
n=[]
for x in r if isinstance(r,list) else []:
 n.append(x if isinstance(x,str) else x.get("id") or x.get("name") or x.get("model") or "")
sys.exit(0 if expected in n else 1)
' "$ACESTEP_CONFIG_PATH"; then
      ACE_READY=1
      break
    fi
  fi
  if ! kill -0 "$ACE_PID" 2>/dev/null; then
    echo "ACE-Step process exited before the configured model became ready. Review logs/acestep-api.log." >&2
    tail -n 80 "$ROOT/logs/acestep-api.log" >&2 || true
    exit 1
  fi
  sleep 3
done
if [[ "$ACE_READY" != "1" ]]; then
  echo "ACE-Step did not report the configured model ready within 9 minutes; web startup is blocked." >&2
  tail -n 80 "$ROOT/logs/acestep-api.log" >&2 || true
  exit 1
fi

# Keep the launcher attached to the web process so stop-local-services.sh can terminate it reliably.
NODE_ENV=production "$ROOT/node_modules/.bin/tsx" server.ts >>"$ROOT/logs/web-api.log" 2>&1 &
WEB_PID=$!
echo "$WEB_PID" > "$ROOT/logs/web-api.pid"
wait "$WEB_PID"
