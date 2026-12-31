#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
pass=0; warn=0; fail=0
ok(){ printf 'PASS  %s\n' "$1"; pass=$((pass+1)); }
warning(){ printf 'WARN  %s\n' "$1"; warn=$((warn+1)); }
error(){ printf 'FAIL  %s\n' "$1"; fail=$((fail+1)); }
version_ge(){ printf '%s\n%s\n' "$2" "$1" | sort -V -C; }

[[ "$(uname -s)" == Linux ]] && ok "Linux host" || error "Linux host required"
[[ "$(uname -m)" == x86_64 ]] && ok "x86_64 architecture" || warning "Host architecture is $(uname -m); confirm all upstream wheels support it"

if command -v node >/dev/null 2>&1; then
  node_v="$(node -p 'process.versions.node')"
  version_ge "$node_v" "22.12.0" && version_ge "23.0.0" "$node_v" && ok "Node.js $node_v" || error "Node.js 22.12.x is required (detected $node_v)"
else error "Node.js 22 is missing"; fi
if command -v npm >/dev/null 2>&1; then
  npm_v="$(npm --version)"
  version_ge "$npm_v" "10.8.0" && ok "npm $npm_v" || error "npm 10.8+ required (detected $npm_v)"
else error "npm is missing"; fi
for py in python3.10 python3.11; do
  if command -v "$py" >/dev/null 2>&1; then ok "$py ($("$py" --version 2>&1))"; else error "$py is required"; fi
done
for bin in git curl ffmpeg ffprobe setsid ps awk sha256sum; do
  command -v "$bin" >/dev/null 2>&1 && ok "$bin" || error "$bin is required"
done
command -v uv >/dev/null 2>&1 && ok "uv package/environment manager" || error "uv is required"
command -v psql >/dev/null 2>&1 && ok "PostgreSQL client (required by database migration)" || error "psql is required to apply the project database migration"

if command -v nvidia-smi >/dev/null 2>&1; then
  if nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader; then
    vram_mib="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | sort -nr | head -1 | tr -d ' ')"
    if [[ "$vram_mib" =~ ^[0-9]+$ ]]; then
      vram_gib=$((vram_mib / 1024))
      (( vram_gib >= 16 )) && ok "NVIDIA GPU visible; largest VRAM approximately ${vram_gib} GiB" || error "Largest GPU has ${vram_gib} GiB; 16 GiB is the project's minimum training gate and 20 GiB is recommended"
    else error "Unable to parse NVIDIA GPU memory"; fi
  else error "nvidia-smi cannot query the GPU"; fi
else error "NVIDIA driver/GPU not visible (nvidia-smi missing); local GPU generation/training cannot be accepted"; fi

free_gib="$(df -BG "$ROOT" | awk 'NR==2 {gsub(/G/,"",$4); print $4}')"
if [[ "$free_gib" =~ ^[0-9]+$ ]]; then
  (( free_gib >= 150 )) && ok "Free disk space ${free_gib} GiB (150 GiB deployment minimum)" || error "Only ${free_gib} GiB free; Naghm deployment requires at least 150 GiB persistent free disk before model installation"
else error "Could not determine free disk space; refusing installation without a verified storage budget"; fi

printf '\nHost check summary: %d PASS, %d WARN, %d FAIL\n' "$pass" "$warn" "$fail"
(( fail == 0 )) || exit 1
