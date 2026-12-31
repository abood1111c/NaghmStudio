#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT/logs"

stop_simple_pid() {
  local name="$1" pidfile="$ROOT/logs/$1.pid" pid cwd cmd
  [[ -f "$pidfile" ]] || return 0
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
    cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
    case "$name" in
      web-api)
        [[ "$cwd" == "$ROOT" && "$cmd" == *tsx* && "$cmd" == *server.ts* ]] || { echo "Refusing to stop web-api: PID no longer identifies this project's Node/tsx server." >&2; return 1; }
        ;;
      music-worker)
        [[ "$cwd" == "$ROOT/services/music-worker" && "$cmd" == *uvicorn* && "$cmd" == *app.main:app* ]] || { echo "Refusing to stop music-worker: PID no longer identifies this project's FastAPI worker." >&2; return 1; }
        ;;
      *) echo "Unknown managed process name: $name" >&2; return 1 ;;
    esac
    kill -TERM "$pid" 2>/dev/null || true
    for _ in {1..30}; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
}

stop_managed_acestep() {
  local pidfile="$ROOT/logs/acestep-api.pid" pid cwd cmd pgid
  [[ -f "$pidfile" ]] || return 0
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [[ ! "$pid" =~ ^[0-9]+$ ]] || ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$pidfile"
    return 0
  fi
  cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
  cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
  pgid="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
  if [[ "$cwd" != "$ROOT/engines/ACE-Step-1.5" || "$cmd" != *acestep-api* || "$pgid" != "$pid" ]]; then
    echo "Refusing to stop ACE-Step: PID file does not identify the project's isolated ACE-Step process group." >&2
    return 1
  fi
  kill -TERM -- "-$pid" 2>/dev/null || true
  for _ in {1..225}; do
    if ! ps -eo pgid=,stat= | awk -v group="$pid" '$1 == group && $2 !~ /^Z/ { found=1 } END { exit !found }'; then
      rm -f "$pidfile"
      return 0
    fi
    sleep 0.2
  done
  kill -KILL -- "-$pid" 2>/dev/null || true
  sleep 1
  if ps -eo pgid=,stat= | awk -v group="$pid" '$1 == group && $2 !~ /^Z/ { found=1 } END { exit !found }'; then
    echo "ACE-Step process group did not terminate cleanly." >&2
    return 1
  fi
  rm -f "$pidfile"
}

# Stop the public entrypoint and worker first; then stop only the verified managed ACE-Step group.
stop_simple_pid web-api
stop_simple_pid music-worker
stop_managed_acestep
