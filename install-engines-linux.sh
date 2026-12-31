#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [[ -f .env ]]; then set -a; source .env; set +a; fi
ACESTEP_CONFIG_PATH="${ACESTEP_CONFIG_PATH:-${ACESTEP_MODEL:-acestep-v15-xl-sft}}"
ACESTEP_MODEL="${ACESTEP_MODEL:-$ACESTEP_CONFIG_PATH}"
[[ "$ACESTEP_CONFIG_PATH" == "$ACESTEP_MODEL" ]] || { echo "ACESTEP_MODEL and ACESTEP_CONFIG_PATH must match." >&2; exit 1; }
ENGINES="$ROOT/engines"
MODELS="$ROOT/models/music"
LOCK_FILE="$ENGINES/engine-lock.json"
mkdir -p "$ENGINES" "$MODELS/heartmula/ckpt" "$MODELS/separator" "$MODELS/huggingface" "$ROOT/logs"

for bin in git ffmpeg ffprobe sha256sum python3.10 python3.11 nvidia-smi; do
  command -v "$bin" >/dev/null 2>&1 || { echo "Missing required command: $bin" >&2; exit 1; }
done
command -v uv >/dev/null 2>&1 || { echo "Install uv first: https://docs.astral.sh/uv/" >&2; exit 1; }

# Refuse to download multi-gigabyte checkpoints onto a host that cannot run the
# three core local engines. These are Naghm deployment gates, not upstream claims.
GPU_QUERY="$(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)" || {
  echo "NVIDIA GPU is not accessible from this host. z.ai is hosting only; provision a CUDA-visible NVIDIA instance." >&2
  exit 1
}
GPU_VRAM_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | sort -nr | head -1 | tr -d ' ')"
[[ "$GPU_VRAM_MIB" =~ ^[0-9]+$ ]] && (( GPU_VRAM_MIB >= 16384 )) || {
  echo "Naghm training requires at least 16 GiB visible VRAM; 20 GiB+ is recommended. Detected: ${GPU_VRAM_MIB:-unknown} MiB." >&2
  exit 1
}
FREE_GIB="$(df -BG "$ROOT" | awk 'NR==2 {gsub(/G/,"",$4); print $4}')"
[[ "$FREE_GIB" =~ ^[0-9]+$ ]] && (( FREE_GIB >= 150 )) || {
  echo "Naghm installation requires at least 150 GiB free persistent disk for engine sources, checkpoints, environments and training tensors. Detected: ${FREE_GIB:-unknown} GiB." >&2
  exit 1
}
printf 'NVIDIA host gate passed: %s\nFree persistent disk: %s GiB\n' "$GPU_QUERY" "$FREE_GIB"
if ! command -v hf >/dev/null 2>&1; then
  uv tool install huggingface_hub
  export PATH="$HOME/.local/bin:$PATH"
fi
command -v hf >/dev/null 2>&1 || { echo "Hugging Face CLI (hf) is not on PATH." >&2; exit 1; }

export HF_HOME="$MODELS/huggingface"
export HUGGINGFACE_HUB_CACHE="$HF_HOME/hub"
export HF_HUB_DISABLE_TELEMETRY=1
export ACESTEP_CHECKPOINTS_DIR="$MODELS/acestep/checkpoints"
export ACESTEP_CONFIG_PATH
export ACESTEP_LM_MODEL_PATH="${ACESTEP_LM_MODEL_PATH:-acestep-5Hz-lm-1.7B}"
export ACESTEP_DOWNLOAD_SOURCE=huggingface
UPDATE="${NAGHM_UPDATE_ENGINES:-0}"

# First install resolves the official default branches to immutable commit IDs and records them.
# Later installs reuse recorded commits. Set NAGHM_UPDATE_ENGINES=1 to deliberately refresh.
checkout_repo() {
  local name="$1" url="$2" target="$3" ref_env="$4"
  local requested_ref="${!ref_env:-}" lock_ref=""
  if [[ -z "$requested_ref" && -f "$LOCK_FILE" && "$UPDATE" != "1" ]]; then
    lock_ref="$(python3.11 - "$LOCK_FILE" "$name" <<'PY'
import json, sys
try:
    value=json.load(open(sys.argv[1], encoding='utf-8')).get('repositories', {}).get(sys.argv[2], {}).get('commit', '')
except Exception:
    value=''
print(value)
PY
)"
  fi
  if [[ ! -d "$target/.git" ]]; then
    git clone --filter=blob:none --no-checkout "$url" "$target"
  else
    git -C "$target" remote set-url origin "$url"
  fi
  if [[ -n "$lock_ref" ]]; then
    if ! git -C "$target" cat-file -e "$lock_ref^{commit}" 2>/dev/null; then
      git -C "$target" fetch --depth 1 origin "$lock_ref"
    fi
    git -C "$target" checkout --detach "$lock_ref"
  else
    local ref="${requested_ref:-main}"
    git -C "$target" fetch --depth 1 origin "$ref"
    git -C "$target" checkout --detach FETCH_HEAD
  fi
  git -C "$target" rev-parse HEAD
}

# Resolve Hugging Face branch/tag names once to immutable commit SHAs, and reuse the lock thereafter.
resolve_hf_revision() {
  local model_key="$1" repo_id="$2" env_name="$3"
  local explicit="${!env_name:-}" lock_ref=""
  if [[ -z "$explicit" && -f "$LOCK_FILE" && "$UPDATE" != "1" ]]; then
    lock_ref="$(python3.11 - "$LOCK_FILE" "$model_key" <<'PY'
import json, sys
try:
    entry=json.load(open(sys.argv[1], encoding='utf-8')).get('models', {}).get(sys.argv[2], {})
except Exception:
    entry={}
print(entry.get('revision', '') if isinstance(entry, dict) else '')
PY
)"
  fi
  if [[ -n "$lock_ref" ]]; then
    printf '%s\n' "$lock_ref"
  else
    "$ROOT/scripts/resolve_hf_revision.py" "$repo_id" "${explicit:-main}"
  fi
}

ACE_COMMIT="$(checkout_repo ACE-Step-1.5 https://github.com/ACE-Music/ACE-Step-1.5.git "$ENGINES/ACE-Step-1.5" NAGHM_ACE_STEP_REF)"
HEART_COMMIT="$(checkout_repo heartlib https://github.com/HeartMuLa/heartlib.git "$ENGINES/heartlib" NAGHM_HEARTMULA_REF)"
HEART_GEN_REV="$(resolve_hf_revision HeartMuLaGen HeartMuLa/HeartMuLaGen NAGHM_HEARTMULA_GEN_MODEL_REF)"
HEART_3B_REV="$(resolve_hf_revision HeartMuLa3B HeartMuLa/HeartMuLa-oss-3B-happy-new-year NAGHM_HEARTMULA_3B_MODEL_REF)"
HEART_CODEC_REV="$(resolve_hf_revision HeartCodec HeartMuLa/HeartCodec-oss-20260123 NAGHM_HEARTCODEC_MODEL_REF)"

sync_uv_project() {
  local name="$1" repo="$2" python_version="$3" lock_copy="$ENGINES/dependency-locks/$1.uv.lock"
  mkdir -p "$ENGINES/dependency-locks"
  if ! git -C "$repo" ls-files --error-unmatch uv.lock >/dev/null 2>&1; then
    if [[ "$UPDATE" == "1" ]]; then
      rm -f "$repo/uv.lock"
    elif [[ -s "$lock_copy" ]]; then
      cp "$lock_copy" "$repo/uv.lock"
    fi
  fi
  if [[ ! -s "$repo/uv.lock" ]]; then (cd "$repo" && uv lock --python "$python_version"); fi
  (cd "$repo" && uv sync --python "$python_version" --frozen)
  cp "$repo/uv.lock" "$lock_copy"
}
sync_uv_project ace-step "$ENGINES/ACE-Step-1.5" 3.11
sync_uv_project heartlib "$ENGINES/heartlib" 3.10

verify_cuda_python() {
  local label="$1" python_bin="$2"
  [[ -x "$python_bin" ]] || { echo "$label Python executable is missing: $python_bin" >&2; return 1; }
  if ! "$python_bin" - <<'PY'
import sys
try:
    import torch
except Exception as exc:
    print(f"PyTorch import failed: {exc}", file=sys.stderr)
    raise SystemExit(2)
print(f"PyTorch {torch.__version__}; CUDA build={torch.version.cuda}; CUDA available={torch.cuda.is_available()}")
if not torch.cuda.is_available():
    raise SystemExit(3)
for i in range(torch.cuda.device_count()):
    print(f"GPU {i}: {torch.cuda.get_device_name(i)}; VRAM={torch.cuda.get_device_properties(i).total_memory // (1024**3)} GiB")
PY
  then
    echo "$label Python environment cannot access CUDA. Install the CUDA-enabled PyTorch wheel compatible with the server driver before continuing." >&2
    return 1
  fi
}
verify_cuda_python "ACE-Step" "$ENGINES/ACE-Step-1.5/.venv/bin/python"
verify_cuda_python "HeartMuLa" "$ENGINES/heartlib/.venv/bin/python"

# Download the VAE/embedding core, selected XL DiT and LM using the official ACE-Step downloader.
# The checkpoints live under the project's protected model directory, not the source ZIP.
(
  cd "$ENGINES/ACE-Step-1.5"
  uv run acestep-download --model acestep-v15-turbo
  uv run acestep-download --model "$ACESTEP_CONFIG_PATH"
  uv run acestep-download --model "$ACESTEP_LM_MODEL_PATH"
)
for checkpoint_dir in "$ACESTEP_CHECKPOINTS_DIR/$ACESTEP_CONFIG_PATH" "$ACESTEP_CHECKPOINTS_DIR/$ACESTEP_LM_MODEL_PATH"; do
  [[ -d "$checkpoint_dir" ]] || { echo "ACE-Step checkpoint folder missing: $checkpoint_dir" >&2; exit 1; }
  find "$checkpoint_dir" -type f \( -name '*.safetensors' -o -name '*.ckpt' -o -name '*.bin' \) -size +1M -print -quit | grep -q . || { echo "No real weight file found in $checkpoint_dir" >&2; exit 1; }
done

# Training V2 preprocessing loads these shared components independently of the DiT.
# Its upstream loader can return None when a folder is absent, so fail here instead
# of recording a false-positive training-ready install.
for shared_dir in "$ACESTEP_CHECKPOINTS_DIR/vae" "$ACESTEP_CHECKPOINTS_DIR/Qwen3-Embedding-0.6B"; do
  [[ -d "$shared_dir" ]] || { echo "Required ACE-Step shared preprocessing folder is missing: $shared_dir" >&2; exit 1; }
  [[ -f "$shared_dir/config.json" ]] || { echo "Required config.json is missing: $shared_dir" >&2; exit 1; }
  find "$shared_dir" -type f \( -name '*.safetensors' -o -name '*.ckpt' -o -name '*.bin' -o -name '*.pt' \) -size +1M -print -quit | grep -q . || { echo "No real shared preprocessing weights found: $shared_dir" >&2; exit 1; }
done
QWEN_DIR="$ACESTEP_CHECKPOINTS_DIR/Qwen3-Embedding-0.6B"
[[ -s "$QWEN_DIR/tokenizer.json" || -s "$QWEN_DIR/tokenizer_config.json" ]] || { echo "Qwen3 tokenizer files are missing: $QWEN_DIR" >&2; exit 1; }

# The upstream V2 path validator's alias map may omit XL aliases, while its
# model loader understands xl_sft/xl_base/xl_turbo. Create a local alias symlink
# so both components resolve the SAME selected XL checkpoint and its silence latent.
case "$ACESTEP_CONFIG_PATH" in
  acestep-v15-xl-turbo) ACE_TRAINING_ALIAS=xl_turbo ;;
  acestep-v15-xl-base) ACE_TRAINING_ALIAS=xl_base ;;
  acestep-v15-xl-sft) ACE_TRAINING_ALIAS=xl_sft ;;
  *) ACE_TRAINING_ALIAS="" ;;
esac
if [[ -n "$ACE_TRAINING_ALIAS" ]]; then
  MODEL_DIR="$ACESTEP_CHECKPOINTS_DIR/$ACESTEP_CONFIG_PATH"
  [[ -f "$MODEL_DIR/config.json" ]] || { echo "ACE-Step model config.json is missing: $MODEL_DIR" >&2; exit 1; }
  if [[ ! -f "$ACESTEP_CHECKPOINTS_DIR/silence_latent.pt" && ! -f "$MODEL_DIR/silence_latent.pt" ]]; then
    echo "ACE-Step silence_latent.pt is missing for the selected XL training model." >&2; exit 1
  fi
  ALIAS_PATH="$ACESTEP_CHECKPOINTS_DIR/$ACE_TRAINING_ALIAS"
  if [[ -e "$ALIAS_PATH" && ! -L "$ALIAS_PATH" ]]; then
    [[ "$(readlink -f "$ALIAS_PATH")" == "$(readlink -f "$MODEL_DIR")" ]] || { echo "Refusing to replace a non-symlink training alias: $ALIAS_PATH" >&2; exit 1; }
  else
    ln -sfn "$ACESTEP_CONFIG_PATH" "$ALIAS_PATH"
  fi
  [[ "$(readlink -f "$ALIAS_PATH")" == "$(readlink -f "$MODEL_DIR")" ]] || { echo "ACE-Step XL training alias does not resolve to the selected checkpoint." >&2; exit 1; }
  echo "ACE-Step Training V2 XL alias ready: $ACE_TRAINING_ALIAS -> $ACESTEP_CONFIG_PATH"
fi

# Official HeartMuLa checkpoints, each pulled at a recorded immutable Hugging Face revision.
hf download HeartMuLa/HeartMuLaGen --revision "$HEART_GEN_REV" --local-dir "$MODELS/heartmula/ckpt"
hf download HeartMuLa/HeartMuLa-oss-3B-happy-new-year --revision "$HEART_3B_REV" --local-dir "$MODELS/heartmula/ckpt/HeartMuLa-oss-3B"
hf download HeartMuLa/HeartCodec-oss-20260123 --revision "$HEART_CODEC_REV" --local-dir "$MODELS/heartmula/ckpt/HeartCodec-oss"

# Run a short, real HeartMuLa generation with the official CLI. This validates
# checkpoint loading/decoding on the installed GPU; it is not a listening-quality benchmark.
HEART_TEST_DIR="$(mktemp -d)"
trap 'rm -rf "$HEART_TEST_DIR"' EXIT
printf '[Verse]\nThe music rises with the morning light\n[Chorus]\nA melody carries through the night\n' > "$HEART_TEST_DIR/lyrics.txt"
printf 'Arabic pop,orchestral,cinematic,medium tempo\n' > "$HEART_TEST_DIR/tags.txt"
HEART_TEST_OUTPUT="$HEART_TEST_DIR/heartmula-smoke-test.mp3"
(
  cd "$ENGINES/heartlib"
  .venv/bin/python examples/run_music_generation.py \
    --model_path="$MODELS/heartmula/ckpt" --version=3B \
    --lyrics="$HEART_TEST_DIR/lyrics.txt" --tags="$HEART_TEST_DIR/tags.txt" \
    --save_path="$HEART_TEST_OUTPUT" --max_audio_length_ms=30000 --lazy_load true
)
[[ -s "$HEART_TEST_OUTPUT" ]] || { echo "HeartMuLa smoke generation produced no audio file." >&2; exit 1; }
HEART_TEST_DURATION="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$HEART_TEST_OUTPUT")"
awk -v d="$HEART_TEST_DURATION" 'BEGIN { exit !(d >= 5 && d <= 45) }' || { echo "HeartMuLa smoke output has invalid duration: $HEART_TEST_DURATION" >&2; exit 1; }
rm -rf "$HEART_TEST_DIR"
trap - EXIT

# Worker and separator runtime. GPU readiness is checked in this exact Python environment.
if [[ "$UPDATE" == "1" ]]; then rm -rf "$ROOT/services/music-worker/.venv"; fi
python3.11 -m venv "$ROOT/services/music-worker/.venv"
"$ROOT/services/music-worker/.venv/bin/pip" install --upgrade pip
if [[ "$UPDATE" != "1" && -s "$ENGINES/worker-python-freeze.lock.txt" ]]; then
  "$ROOT/services/music-worker/.venv/bin/pip" install -r "$ENGINES/worker-python-freeze.lock.txt"
else
  "$ROOT/services/music-worker/.venv/bin/pip" install -r "$ROOT/services/music-worker/requirements.txt"
  "$ROOT/services/music-worker/.venv/bin/pip" install 'audio-separator[gpu]'
  "$ROOT/services/music-worker/.venv/bin/pip" freeze > "$ENGINES/worker-python-freeze.lock.txt"
fi
verify_cuda_python "BS-RoFormer worker" "$ROOT/services/music-worker/.venv/bin/python"

# Require the CUDA execution provider specifically; audio-separator can otherwise
# fall back to CPU while still returning successful output.
SEPARATOR_ENV_INFO="$("$ROOT/services/music-worker/.venv/bin/audio-separator" --env_info 2>&1)" || {
  printf '%s\n' "$SEPARATOR_ENV_INFO" >&2
  echo "audio-separator environment check failed." >&2
  exit 1
}
printf '%s\n' "$SEPARATOR_ENV_INFO"
grep -Fq "CUDAExecutionProvider available" <<<"$SEPARATOR_ENV_INFO" || {
  echo "ONNX Runtime CUDAExecutionProvider is unavailable; refusing a CPU fallback for the core separator." >&2
  exit 1
}

# Execute a real BS-RoFormer inference smoke test. The fixture checks model/runtime wiring only, not separation quality.
TEST_DIR="$(mktemp -d)"
trap 'rm -rf "$TEST_DIR"' EXIT
ffmpeg -hide_banner -loglevel error -f lavfi -i "sine=frequency=440:duration=12" -ac 2 -ar 44100 -c:a pcm_s16le "$TEST_DIR/separator-smoke-test.wav"
"$ROOT/services/music-worker/.venv/bin/audio-separator" "$TEST_DIR/separator-smoke-test.wav" \
  --model_filename model_bs_roformer_ep_317_sdr_12.9755.ckpt \
  --model_file_dir "$MODELS/separator" --output_dir "$TEST_DIR/output" --output_format WAV
BS_ROFORMER_CHECKPOINT="$MODELS/separator/model_bs_roformer_ep_317_sdr_12.9755.ckpt"
[[ -s "$BS_ROFORMER_CHECKPOINT" ]] || { echo "BS-RoFormer checkpoint download failed." >&2; exit 1; }
BS_ROFORMER_SHA256="$(sha256sum "$BS_ROFORMER_CHECKPOINT" | awk '{print $1}')"
EXPECTED_BS_ROFORMER_SHA256="5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa"
[[ "$BS_ROFORMER_SHA256" == "$EXPECTED_BS_ROFORMER_SHA256" ]] || { echo "Unexpected BS-RoFormer checkpoint SHA-256; refusing an unverified model file." >&2; exit 1; }
mapfile -t STEM_OUTPUTS < <(find "$TEST_DIR/output" -maxdepth 1 -type f -name '*.wav' -size +4k | sort)
(( ${#STEM_OUTPUTS[@]} >= 2 )) || { echo "BS-RoFormer smoke test did not return two valid WAV stems." >&2; exit 1; }
for output in "${STEM_OUTPUTS[@]}"; do
  ffprobe -v error -show_entries format=duration -of csv=p=0 "$output" | grep -Eq '^[0-9]+([.][0-9]+)?$' || { echo "Invalid separator output: $output" >&2; exit 1; }
done

python3.11 - "$LOCK_FILE" "$ACE_COMMIT" "$HEART_COMMIT" "$HEART_GEN_REV" "$HEART_3B_REV" "$HEART_CODEC_REV" <<'PY'
import json, pathlib, sys, datetime, hashlib
lock_path=pathlib.Path(sys.argv[1])
lock={
  "schema_version": 2,
  "recorded_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
  "repositories": {
    "ACE-Step-1.5": {"url": "https://github.com/ACE-Music/ACE-Step-1.5.git", "commit": sys.argv[2]},
    "heartlib": {"url": "https://github.com/HeartMuLa/heartlib.git", "commit": sys.argv[3]},
  },
  "models": {
    "HeartMuLaGen": {"repo": "HeartMuLa/HeartMuLaGen", "revision": sys.argv[4]},
    "HeartMuLa3B": {"repo": "HeartMuLa/HeartMuLa-oss-3B-happy-new-year", "revision": sys.argv[5]},
    "HeartCodec": {"repo": "HeartMuLa/HeartCodec-oss-20260123", "revision": sys.argv[6]},
    "BS-RoFormer": {"file": "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "sha256": "5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa", "license": "MIT checkpoint card; verify training-data rights before commercial use"},
  },
  "dependency_lock_sha256": {},
  "note": "Git engine sources and Hugging Face model revisions are pinned to immutable commit IDs. Python dependency lock files and the BS-RoFormer checkpoint are SHA-256 pinned.",
}
for relative in ("engines/dependency-locks/ace-step.uv.lock", "engines/dependency-locks/heartlib.uv.lock", "engines/worker-python-freeze.lock.txt"):
    candidate=lock_path.parent.parent / relative
    if candidate.is_file():
        lock["dependency_lock_sha256"][relative]=hashlib.sha256(candidate.read_bytes()).hexdigest()
lock_path.write_text(json.dumps(lock, indent=2)+"\n", encoding="utf-8")
PY
python3.11 "$ROOT/scripts/capture_hf_cache_lock.py"
python3.11 "$ROOT/scripts/hash-model-assets.py" --build

cat <<INFO

Engine sources and model checkpoints installed.
ACE-Step commit: $ACE_COMMIT
HeartMuLa commit: $HEART_COMMIT
HeartMuLaGen revision: $HEART_GEN_REV
HeartMuLa 3B revision: $HEART_3B_REV
HeartCodec revision: $HEART_CODEC_REV
BS-RoFormer SHA-256: $BS_ROFORMER_SHA256
Engine lock: $LOCK_FILE
Worker Python environment: $ROOT/services/music-worker/.venv
Hugging Face model/cache root: $HF_HOME

ACE-Step API: bash scripts/start-local-services.sh
HeartMuLa environment: $ENGINES/heartlib/.venv
Worker environment: $ROOT/services/music-worker/.venv

IMPORTANT:
- ACE-Step XL requires an appropriate NVIDIA VRAM/offload configuration.
- HeartMuLa is enabled only when CUDA is available inside its own Python environment.
- BS-RoFormer is enabled only after a real checkpoint hash and successful two-stem inference smoke test.
- The smoke-test tone validates runtime wiring only; it does not measure separation quality on real songs.
- Only the three declared core engines are installed: ACE-Step, HeartMuLa and BS-RoFormer.
- z.ai is the host only; no z.ai-specific inference or model engine is used.
- A SHA-256 manifest of all installed model/config assets is written to models/music/checkpoint-sha256.json.
INFO
