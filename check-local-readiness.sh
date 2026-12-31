#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
set -a; [[ -f .env ]] && source .env; set +a
: "${NAGHM_INTERNAL_TOKEN:?Set NAGHM_INTERNAL_TOKEN in .env}"
curl --fail --silent --show-error -H "Authorization: Bearer $NAGHM_INTERNAL_TOKEN" http://127.0.0.1:8100/api/v1/engines | python3.11 -m json.tool
python3.11 - <<'PY'
import json, urllib.request, os
url='http://127.0.0.1:8100/api/v1/engines'
req=urllib.request.Request(url,headers={'Authorization':'Bearer '+os.environ['NAGHM_INTERNAL_TOKEN']})
with urllib.request.urlopen(req,timeout=20) as r: data=json.load(r)
engines=data.get('engines',{})
required=['acestep','heartmula','separator']
print('\nAcceptance result:')
for name in required:
    item=engines.get(name,{})
    print(f"- {name}: {'READY' if item.get('ready') else 'NOT READY'}")
missing=[name for name in required if not engines.get(name,{}).get('ready')]
if missing:
    raise SystemExit('FAIL: required core engine(s) are not ready: '+', '.join(missing)+'. Production acceptance is blocked.')
PY


# Training readiness is deliberately reported separately from inference readiness.
curl --fail --silent --show-error \
  -H "Authorization: Bearer $NAGHM_INTERNAL_TOKEN" \
  http://127.0.0.1:8100/api/v1/training/system | python3.11 -m json.tool
python3.11 - <<'PY'
import json, urllib.request, os
req=urllib.request.Request('http://127.0.0.1:8100/api/v1/training/system',headers={'Authorization':'Bearer '+os.environ['NAGHM_INTERNAL_TOKEN']})
with urllib.request.urlopen(req,timeout=60) as r: data=json.load(r)
hw=data.get('hardware',{})
print('\nTraining readiness (separate from generation):')
print(f"- ACE-Step training CLI contract: {'READY' if data.get('training_cli_contract_verified') else 'NOT READY'}")
print(f"- CUDA in ACE-Step Python environment: {'READY' if hw.get('cuda_available') else 'NOT READY'}")
print(f"- Detected maximum GPU VRAM: {hw.get('max_device_vram_gb', 0):.1f} GB")
print(f"- Minimum / recommended VRAM: {data.get('minimum_vram_gb')} / {data.get('recommended_vram_gb')} GB")
print(f"- Trainable engine: {data.get('training_engine')}")
print(f"- Adapter activation through native REST: {'READY' if data.get('adapter_inference_api_supported') else 'NOT SUPPORTED BY PINNED UPSTREAM API'}")
if not data.get('training_cli_contract_verified') or not hw.get('cuda_available') or hw.get('max_device_vram_gb', 0) < data.get('minimum_vram_gb', 16):
    print('WARNING: real model training remains disabled until all training prerequisites are ready.')
PY
