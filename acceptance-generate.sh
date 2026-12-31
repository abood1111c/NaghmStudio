#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
set -a; [[ -f .env ]] && source .env; set +a
: "${NAGHM_INTERNAL_TOKEN:?Set NAGHM_INTERNAL_TOKEN in .env}"
BASE_URL="${NAGHM_WORKER_URL:-http://127.0.0.1:8100}"
OUT_DIR="$ROOT/storage/acceptance-tests"
mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"
JOB_RESPONSE="$(curl --fail --silent --show-error \
  -H "Authorization: Bearer $NAGHM_INTERNAL_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title":"Naghm local engine acceptance","prompt":"Create a short polished Arabic Gulf-inspired instrumental demo with warm oud-like plucked strings, restrained Gulf percussion, clear melodic phrasing, balanced studio mix and no imitation of any known recording.","lyrics":"[Instrumental]","language":"ar","dialect":"Gulf Arabic instrumental style","maqam":"Bayati","rhythm":"Khaleeji","voice":"instrumental","engine":"acestep","duration_sec":20}' \
  "$BASE_URL/api/v1/generate")"
JOB_ID="$(python3.11 -c 'import json,sys; print(json.load(sys.stdin)["job_id"])' <<<"$JOB_RESPONSE")"
[[ "$JOB_ID" =~ ^[a-f0-9-]{36}$ ]] || { echo "Worker returned an invalid job ID." >&2; exit 1; }
printf 'Queued local ACE-Step acceptance job: %s\n' "$JOB_ID"
DEADLINE=$((SECONDS + ${NAGHM_ACCEPTANCE_TIMEOUT_SECONDS:-2400}))
STATUS="queued"
while (( SECONDS < DEADLINE )); do
  JOB="$(curl --fail --silent --show-error -H "Authorization: Bearer $NAGHM_INTERNAL_TOKEN" "$BASE_URL/api/v1/jobs/$JOB_ID")"
  STATUS="$(python3.11 -c 'import json,sys; print(json.load(sys.stdin)["status"])' <<<"$JOB")"
  case "$STATUS" in
    succeeded) break ;;
    failed|stopped) echo "$JOB" | python3.11 -m json.tool >&2; exit 1 ;;
  esac
  sleep 5
done
[[ "$STATUS" == succeeded ]] || { echo "Acceptance generation timed out after ${NAGHM_ACCEPTANCE_TIMEOUT_SECONDS:-2400}s." >&2; exit 1; }
OUTPUT="$OUT_DIR/naghm-acceptance-$JOB_ID.audio"
curl --fail --silent --show-error -H "Authorization: Bearer $NAGHM_INTERNAL_TOKEN" \
  "$BASE_URL/api/v1/audio/$JOB_ID" -o "$OUTPUT"
ffprobe -v error -show_entries format=duration,format_name -show_streams -of json "$OUTPUT" > "$OUTPUT.ffprobe.json"
python3.11 - "$OUTPUT" "$OUTPUT.ffprobe.json" <<'PY'
import json, pathlib, sys
f=pathlib.Path(sys.argv[1]); data=json.load(open(sys.argv[2],encoding='utf-8'))
duration=float(data['format']['duration'])
audio=[s for s in data.get('streams',[]) if s.get('codec_type')=='audio']
if f.stat().st_size < 64_000 or duration < 14 or not audio:
    raise SystemExit('FAIL: output did not pass size, audio-stream and duration checks')
print(f'PASS: {f} ({f.stat().st_size:,} bytes, {duration:.2f}s, {audio[0].get("codec_name")})')
PY
