from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import tempfile
import sys
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ROOT.parent.parent
DATA_DIR = Path(os.getenv("NAGHM_WORKER_DATA", str(ROOT / "data"))).resolve()
OUTPUT_DIR = Path(os.getenv("NAGHM_AUDIO_OUTPUT", str(ROOT.parent.parent / "storage" / "audio"))).resolve()
STEMS_DIR = Path(os.getenv("NAGHM_STEMS_OUTPUT", str(ROOT.parent.parent / "storage" / "stems"))).resolve()
MODEL_DIR = Path(os.getenv("NAGHM_MODEL_DIR", str(ROOT.parent.parent / "models" / "music"))).resolve()
TRAINING_ROOT = Path(os.getenv("NAGHM_TRAINING_ROOT", str(PROJECT_ROOT / "data" / "training"))).resolve()
TRAINING_DATASETS_DIR = TRAINING_ROOT / "datasets"
TRAINING_RUNS_DIR = MODEL_DIR / "training-runs"
ACESTEP_REPO = Path(os.getenv("ACESTEP_REPO", str(PROJECT_ROOT / "engines" / "ACE-Step-1.5"))).resolve()
ACESTEP_PYTHON = Path(os.getenv("ACESTEP_PYTHON", str(ACESTEP_REPO / ".venv" / "bin" / "python"))).resolve()
ACESTEP_CHECKPOINTS_ROOT = Path(os.getenv("ACESTEP_CHECKPOINTS_DIR", str(MODEL_DIR / "acestep" / "checkpoints"))).resolve()
ACESTEP_SERVICE_MANAGED = os.getenv("ACESTEP_SERVICE_MANAGED", "0").strip().lower() in {"1", "true", "yes"}
ACESTEP_API_PID_FILE = Path(os.getenv("ACESTEP_API_PID_FILE", str(PROJECT_ROOT / "logs" / "acestep-api.pid"))).resolve()
ACESTEP_API_LOG_FILE = Path(os.getenv("ACESTEP_API_LOG_FILE", str(PROJECT_ROOT / "logs" / "acestep-api.log"))).resolve()
ACESTEP_API_HOST = os.getenv("ACESTEP_API_HOST", "127.0.0.1")
ACESTEP_API_PORT = int(os.getenv("ACESTEP_API_PORT", "8001"))
MAX_TRAINING_ARCHIVE_BYTES = int(os.getenv("NAGHM_MAX_TRAINING_ARCHIVE_BYTES", str(8 * 1024 * 1024 * 1024)))
MAX_TRAINING_EXTRACTED_BYTES = int(os.getenv("NAGHM_MAX_TRAINING_EXTRACTED_BYTES", str(30 * 1024 * 1024 * 1024)))
MAX_TRAINING_ARCHIVE_FILES = int(os.getenv("NAGHM_MAX_TRAINING_ARCHIVE_FILES", "5000"))
TRAINING_MIN_VRAM_GB = float(os.getenv("NAGHM_TRAINING_MIN_VRAM_GB", "16"))
ACE_VARIANT_DIRS = {
    "turbo": "acestep-v15-turbo", "base": "acestep-v15-base", "sft": "acestep-v15-sft",
    "xl_turbo": "acestep-v15-xl-turbo", "xl_base": "acestep-v15-xl-base", "xl_sft": "acestep-v15-xl-sft",
}
# Training V2 model_loader understands XL aliases and uses them to resolve the
# correct XL silence_latent. install-engines-linux.sh creates a matching alias
# symlink so the older CLI path validator also accepts that same alias.
ACE_TRAINING_CLI_VARIANTS = {key: key for key in ACE_VARIANT_DIRS}
EDIT_INPUT_DIR = DATA_DIR / "edit_inputs"
DB_PATH = DATA_DIR / "jobs.sqlite3"
INTERNAL_TOKEN = os.getenv("NAGHM_INTERNAL_TOKEN", "")
ACE_URL = os.getenv("ACESTEP_URL", "http://127.0.0.1:8001").rstrip("/")
ACE_MODEL = os.getenv("ACESTEP_MODEL", "acestep-v15-xl-sft")
ACE_API_KEY = os.getenv("ACESTEP_API_KEY", "")
HEARTMULA_REPO = Path(os.getenv("HEARTMULA_REPO", str(ROOT.parent.parent / "engines" / "heartlib"))).resolve()
HEARTMULA_CHECKPOINTS = Path(os.getenv("HEARTMULA_CHECKPOINTS", str(MODEL_DIR / "heartmula" / "ckpt"))).resolve()
HEARTMULA_PYTHON = os.getenv("HEARTMULA_PYTHON", str(HEARTMULA_REPO / ".venv" / "bin" / "python"))
SEPARATOR_BIN = os.getenv("AUDIO_SEPARATOR_BIN", str(Path(sys.executable).parent / "audio-separator"))
SEPARATOR_MODEL = os.getenv("SEPARATOR_MODEL_FILENAME", "model_bs_roformer_ep_317_sdr_12.9755.ckpt")
SEPARATOR_MODEL_DIR = Path(os.getenv("SEPARATOR_MODEL_DIR", str(MODEL_DIR / "separator"))).resolve()
# Naghm's core separator is BS-RoFormer. No optional/non-core separator engines
# are exposed by this deployment profile.
SEPARATOR_PROFILES: dict[str, dict[str, Any]] = {
    "two_stem": {
        "model": SEPARATOR_MODEL,
        "expected_stems": 2,
        "label": "Vocals + instrumental (BS-RoFormer)",
    },
}
MAX_UPLOAD_BYTES = int(os.getenv("MAX_STEM_UPLOAD_BYTES", str(200 * 1024 * 1024)))
JOB_TIMEOUT_SECONDS = int(os.getenv("MUSIC_JOB_TIMEOUT_SECONDS", "2400"))
POLL_SECONDS = float(os.getenv("ACESTEP_POLL_SECONDS", "2.5"))

for directory in (DATA_DIR, OUTPUT_DIR, STEMS_DIR, MODEL_DIR, SEPARATOR_MODEL_DIR, EDIT_INPUT_DIR, TRAINING_ROOT, TRAINING_DATASETS_DIR, TRAINING_RUNS_DIR):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Naghm Studio Local Music Worker", version="1.0.0")
engine_lock = asyncio.Semaphore(1)
_training_processes: dict[str, asyncio.subprocess.Process] = {}
_training_tasks: dict[str, asyncio.Task[Any]] = {}
_training_cli_ready_cache: tuple[float, bool] | None = None


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    with _db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                request_json TEXT NOT NULL,
                result_json TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS training_datasets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                source_dir TEXT NOT NULL,
                prepared_dir TEXT NOT NULL,
                audit_manifest TEXT NOT NULL,
                track_count INTEGER NOT NULL,
                total_duration_sec REAL NOT NULL,
                tensor_dir TEXT,
                tensor_variant TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS training_runs (
                id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                phase TEXT NOT NULL,
                status TEXT NOT NULL,
                config_json TEXT NOT NULL,
                command_json TEXT NOT NULL,
                output_dir TEXT NOT NULL,
                log_path TEXT NOT NULL,
                pid INTEGER,
                exit_code INTEGER,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )


_init_db()
with _db() as _conn:
    _conn.execute(
        "UPDATE jobs SET status='failed', error='Worker restarted before this job completed; submit a new job.', updated_at=? WHERE status IN ('queued','running')",
        (datetime.now(timezone.utc).isoformat(),),
    )
    _stale_runs = _conn.execute("SELECT id,pid,status FROM training_runs WHERE status IN ('queued','running','stopping')").fetchall()
    for _run in _stale_runs:
        _pid = _run['pid']
        if _pid and Path(f"/proc/{_pid}/cmdline").exists():
            try:
                _cmdline = Path(f"/proc/{_pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
                _cwd = os.readlink(f"/proc/{_pid}/cwd")
                if "acestep.training_v2.cli.train_fixed" in _cmdline and str(ACESTEP_REPO) == _cwd:
                    os.killpg(int(_pid), signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass
        _conn.execute("UPDATE training_runs SET status='interrupted',error='Worker restarted during training. Review the checkpoint directory before resuming.',updated_at=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), _run['id']))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _training_gpu_busy() -> bool:
    with _db() as conn:
        row = conn.execute("SELECT 1 FROM training_runs WHERE status IN ('queued','running','stopping') LIMIT 1").fetchone()
    return row is not None


def _dataset_row(dataset_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM training_datasets WHERE id=?", (dataset_id,)).fetchone()
    return dict(row) if row else None


def _training_run_row(run_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM training_runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        return None
    result = dict(row)
    result["config"] = json.loads(result.pop("config_json"))
    result.pop("command_json", None)
    log_path = Path(result["log_path"])
    result["log_tail"] = _tail_training_log(log_path)
    result.pop("log_path", None)
    result.pop("output_dir", None)
    result.pop("pid", None)
    return result


def _tail_training_log(path: Path, max_lines: int = 80) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])[-16000:]
    except FileNotFoundError:
        return ""


def _variant_checkpoint(variant: str) -> Path:
    folder = ACE_VARIANT_DIRS.get(variant)
    if not folder:
        raise HTTPException(status_code=422, detail="Unsupported ACE-Step training model variant.")
    return ACESTEP_CHECKPOINTS_ROOT / folder


def _checkpoint_ready(variant: str) -> bool:
    folder = _variant_checkpoint(variant)
    if not folder.is_dir() or not (folder / "config.json").is_file():
        return False
    has_weights = any(
        item.is_file() and not item.is_symlink() and item.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.ckpt", "*.bin") for item in folder.rglob(pattern)
    )
    if not has_weights:
        return False
    if not (ACESTEP_CHECKPOINTS_ROOT / "silence_latent.pt").is_file() and not (folder / "silence_latent.pt").is_file():
        return False
    if variant.startswith("xl_"):
        alias = ACESTEP_CHECKPOINTS_ROOT / variant
        try:
            if not alias.is_dir() or alias.resolve() != folder.resolve():
                return False
        except OSError:
            return False
    return True


def _ace_training_shared_assets_status() -> dict[str, Any]:
    """Validate shared VAE and Qwen assets required by ACE-Step Training V2 preprocessing.

    Upstream currently logs and returns None for either missing component instead of
    raising immediately. Naghm fails closed so the UI cannot label preprocessing ready
    when text/audio conditioning would silently be absent.
    """
    vae_dir = ACESTEP_CHECKPOINTS_ROOT / "vae"
    text_dir = ACESTEP_CHECKPOINTS_ROOT / "Qwen3-Embedding-0.6B"

    def has_real_weights(directory: Path) -> bool:
        return directory.is_dir() and any(
            item.is_file() and not item.is_symlink() and item.stat().st_size > 1024 * 1024
            for pattern in ("*.safetensors", "*.bin", "*.pt", "*.ckpt")
            for item in directory.rglob(pattern)
        )

    vae_config = (vae_dir / "config.json").is_file()
    vae_weights = has_real_weights(vae_dir)
    text_config = (text_dir / "config.json").is_file()
    text_weights = has_real_weights(text_dir)
    tokenizer = any((text_dir / name).is_file() and (text_dir / name).stat().st_size > 0
                    for name in ("tokenizer.json", "tokenizer_config.json"))
    return {
        "vae_ready": bool(vae_config and vae_weights),
        "vae_config_ready": vae_config,
        "vae_weights_ready": vae_weights,
        "text_encoder_ready": bool(text_config and text_weights),
        "text_encoder_config_ready": text_config,
        "text_encoder_weights_ready": text_weights,
        "tokenizer_ready": tokenizer,
        "all_ready": bool(vae_config and vae_weights and text_config and text_weights and tokenizer),
    }


def _ace_training_hardware() -> dict[str, Any]:
    if not ACESTEP_PYTHON.is_file():
        return {"python_ready": False, "cuda_available": False, "devices": [], "error": f"ACE-Step Python environment not found: {ACESTEP_PYTHON}"}
    command = [
        str(ACESTEP_PYTHON), "-c",
        "import json,torch; d=[]; a=torch.cuda.is_available(); "
        "d=[{'name':torch.cuda.get_device_name(i),'vram_bytes':int(torch.cuda.get_device_properties(i).total_memory)} for i in range(torch.cuda.device_count())] if a else []; "
        "print(json.dumps({'python_ready':True,'cuda_available':a,'devices':d,'torch_version':torch.__version__,'torch_cuda':torch.version.cuda}))",
    ]
    ok, output = _run_probe(command, timeout=30)
    if not ok:
        return {"python_ready": True, "cuda_available": False, "devices": [], "error": output[-1000:]}
    try:
        data = json.loads(output.splitlines()[-1])
        data["minimum_training_vram_gb"] = TRAINING_MIN_VRAM_GB
        data["recommended_training_vram_gb"] = 20
        data["max_device_vram_gb"] = max((d["vram_bytes"] for d in data.get("devices", [])), default=0) / (1024 ** 3)
        return data
    except Exception as exc:
        return {"python_ready": True, "cuda_available": False, "devices": [], "error": f"Invalid CUDA probe result: {exc}; {output[-500:]}"}


def _require_training_hardware() -> dict[str, Any]:
    hardware = _ace_training_hardware()
    if not hardware.get("cuda_available"):
        raise HTTPException(status_code=503, detail="ACE-Step training requires CUDA in the dedicated ACE-Step Python 3.11 environment. CPU-only training is disabled for this production workflow.")
    memory_gb = float(hardware.get("max_device_vram_gb", 0))
    if memory_gb < TRAINING_MIN_VRAM_GB:
        raise HTTPException(status_code=503, detail=f"Training blocked: {memory_gb:.1f} GB VRAM detected; the configured minimum is {TRAINING_MIN_VRAM_GB:.0f} GB. 20 GB or more is recommended for full-length tracks.")
    return hardware


def _ace_training_cli_variant(variant: str) -> str:
    """Return the variant string accepted by upstream Training V2 path validation."""
    try:
        return ACE_TRAINING_CLI_VARIANTS[variant]
    except KeyError as exc:
        raise ValueError(f"Unsupported ACE-Step training variant: {variant}") from exc


def _build_training_preprocess_command(variant: str, prepared_dir: Path, tensor_dir: Path, max_duration: float) -> list[str]:
    prepared = prepared_dir.resolve()
    dataset_json = prepared / "dataset.json"
    if not dataset_json.is_file():
        raise ValueError("ACE-Step Training V2 dataset.json is missing.")
    return [
        str(ACESTEP_PYTHON), "-m", "acestep.training_v2.cli.train_fixed",
        "--plain", "--yes", "--preprocess",
        "--checkpoint-dir", str(ACESTEP_CHECKPOINTS_ROOT),
        "--model-variant", _ace_training_cli_variant(variant),
        "--device", "cuda", "--precision", "auto",
        "--audio-dir", str(prepared),
        "--dataset-json", str(dataset_json),
        "--tensor-output", str(tensor_dir.resolve()),
        "--max-duration", str(max_duration),
    ]


def _build_training_lora_command(variant: str, tensor_dir: Path, output_dir: Path, options: dict[str, Any], run_id: str) -> list[str]:
    command = [
        str(ACESTEP_PYTHON), "-m", "acestep.training_v2.cli.train_fixed",
        "--plain", "--yes",
        "--checkpoint-dir", str(ACESTEP_CHECKPOINTS_ROOT),
        "--model-variant", _ace_training_cli_variant(variant),
        "--device", "cuda", "--precision", "auto",
        "--dataset-dir", str(tensor_dir.resolve()), "--output-dir", str(output_dir.resolve()),
        "--epochs", str(options["epochs"]), "--batch-size", str(options["batch_size"]),
        "--gradient-accumulation", str(options["gradient_accumulation"]),
        "--learning-rate", str(options["learning_rate"]),
        "--seed", str(options["seed"]), "--save-every", str(options["save_every"]),
        "--adapter-type", "lora",
        "--gradient-checkpointing" if options["gradient_checkpointing"] else "--no-gradient-checkpointing",
        "--offload-encoder" if options["offload_encoder"] else "--no-offload-encoder",
        "--log-dir", str(TRAINING_RUNS_DIR / run_id / "tensorboard"),
        "--rank", str(options["rank"]), "--alpha", str(options["alpha"]), "--dropout", str(options["dropout"]),
    ]
    return command


def _training_script_ready() -> bool:
    """Probe the installed upstream CLI contract; file presence alone is not readiness."""
    global _training_cli_ready_cache
    if _training_cli_ready_cache and time.monotonic() - _training_cli_ready_cache[0] < 60:
        return _training_cli_ready_cache[1]
    ready = False
    if ACESTEP_PYTHON.is_file() and (ACESTEP_REPO / "acestep" / "training_v2" / "cli" / "train_fixed.py").is_file():
        ok, output = _run_probe(
            [str(ACESTEP_PYTHON), "-m", "acestep.training_v2.cli.train_fixed", "--help"],
            timeout=45,
        )
        # Every option emitted by our preprocessing and trainer commands must exist in
        # the pinned upstream CLI help. A partial flag probe can falsely mark a
        # different ACE-Step revision ready and fail only after a costly GPU lock.
        required = (
            "--plain", "--yes", "--preprocess", "--checkpoint-dir", "--model-variant",
            "--device", "--precision", "--audio-dir", "--dataset-json", "--tensor-output", "--max-duration",
            "--dataset-dir", "--output-dir", "--epochs", "--batch-size",
            "--gradient-accumulation", "--learning-rate", "--seed", "--save-every",
            "--adapter-type", "--rank", "--alpha", "--dropout", "--gradient-checkpointing",
            "--no-gradient-checkpointing", "--offload-encoder", "--no-offload-encoder", "--log-dir",
        )
        ready = bool(ok and all(flag in output for flag in required))
    _training_cli_ready_cache = (time.monotonic(), ready)
    return ready


def _safe_dataset_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]", "", value).strip(" .-")[:80]
    return cleaned or "Music training dataset"


def _local_only_url(raw: str) -> bool:
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return host in {"localhost", "127.0.0.1", "::1", "acestep", "host.docker.internal"}


def _auth(authorization: str | None = Header(default=None)) -> None:
    if not INTERNAL_TOKEN:
        raise HTTPException(status_code=503, detail="Internal service token is not configured.")
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, INTERNAL_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized internal service request.")


def _job_insert(job_id: str, kind: str, payload: dict[str, Any]) -> None:
    now = _now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO jobs(id,kind,status,request_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (job_id, kind, "queued", json.dumps(payload, ensure_ascii=False), now, now),
        )


def _job_update(job_id: str, status: str, result: dict[str, Any] | None = None, error: str | None = None) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE jobs SET status=?, result_json=?, error=?, updated_at=? WHERE id=?",
            (status, json.dumps(result, ensure_ascii=False) if result is not None else None, error, _now(), job_id),
        )


def _job_get(job_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "kind": row["kind"],
        "status": row["status"],
        "request": json.loads(row["request_json"]),
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _run_probe(command: list[str], timeout: int = 10) -> tuple[bool, str]:
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr).strip()[-2000:]
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


async def _wait_group_dead(pgid: int, timeout: float = 5.0) -> None:
    """Wait until no running (non-zombie) process remains in the group; SIGKILL is asynchronous."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = stat.read_text().rsplit(")", 1)[1].split()
            except (OSError, IndexError):
                continue
            if fields[2] == str(pgid) and fields[0] != "Z":
                break
        else:
            return
        await asyncio.sleep(0.05)


async def _terminate_process_group(
    process: asyncio.subprocess.Process,
    *,
    grace_seconds: float = 10.0,
) -> None:
    """Terminate a subprocess and every child in its private session.

    Callers must launch the process with start_new_session=True. This prevents
    timed-out model workers from retaining CUDA memory after the API job fails.
    """
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=grace_seconds)
        # The parent exited; kill any child that ignored SIGTERM.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await _wait_group_dead(process.pid)
        return
    except asyncio.TimeoutError:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=5.0)
    except asyncio.TimeoutError as exc:
        raise RuntimeError(f"Subprocess group {process.pid} did not terminate after SIGKILL.") from exc


def _torch_cuda_status() -> dict[str, Any]:
    try:
        import torch  # type: ignore

        available = bool(torch.cuda.is_available())
        return {
            "torch_installed": True,
            "cuda_available": available,
            "cuda_device_count": int(torch.cuda.device_count()) if available else 0,
            "cuda_device_names": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())] if available else [],
            "torch_version": str(torch.__version__),
            "cuda_version": getattr(torch.version, "cuda", None),
        }
    except Exception as exc:
        return {"torch_installed": False, "cuda_available": False, "cuda_device_count": 0, "error": str(exc)}


def _ace_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if ACE_API_KEY:
        headers["Authorization"] = f"Bearer {ACE_API_KEY}"
    return headers


async def _probe_ace() -> dict[str, Any]:
    supports_complete = "base" in ACE_MODEL.lower() and "sft" not in ACE_MODEL.lower()
    base = {
        "configured": bool(ACE_URL),
        "local_only": _local_only_url(ACE_URL),
        "health_ok": False,
        "models_ok": False,
        "available_models": [],
        "model": ACE_MODEL,
        "supported_tasks": (["text2music", "cover", "repaint", "complete"] if supports_complete else ["text2music", "cover", "repaint"]),
        "complete_supported": supports_complete,
    }
    if not base["local_only"]:
        base["error"] = "ACE-Step URL must resolve to a local loopback or private Docker service. Remote inference is disabled."
        return base
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
            health = await client.get(f"{ACE_URL}/health", headers=_ace_headers())
            base["health_ok"] = health.is_success
            if health.is_success:
                models = await client.get(f"{ACE_URL}/v1/models", headers=_ace_headers())
                base["models_ok"] = models.is_success
                if models.is_success:
                    payload = models.json()
                    rows: Any = payload
                    if isinstance(payload, dict):
                        rows = payload.get("data", payload.get("models", []))
                        if isinstance(rows, dict):
                            rows = rows.get("models", rows.get("data", []))
                    found: list[str] = []
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, str):
                                found.append(row)
                            elif isinstance(row, dict):
                                value = row.get("id") or row.get("name") or row.get("model")
                                if isinstance(value, str):
                                    found.append(value)
                    base["available_models"] = sorted(set(found))
                    base["model_ready"] = ACE_MODEL in found
                    base["ready"] = bool(base["health_ok"] and base["models_ok"] and base["model_ready"])
                    if not base["ready"]:
                        base["error"] = f"Configured ACE-Step model is not listed: {ACE_MODEL}"
                else:
                    base["error"] = f"ACE-Step /v1/models returned HTTP {models.status_code}"
            else:
                base["error"] = f"ACE-Step /health returned HTTP {health.status_code}"
    except Exception as exc:
        base["error"] = f"ACE-Step is not reachable on this machine: {exc}"
    base.setdefault("ready", False)
    return base


def _probe_heartmula() -> dict[str, Any]:
    script = HEARTMULA_REPO / "examples" / "run_music_generation.py"
    mula_weights = HEARTMULA_CHECKPOINTS / "HeartMuLa-oss-3B"
    codec_weights = HEARTMULA_CHECKPOINTS / "HeartCodec-oss"
    has_mula = mula_weights.exists() and any(
        p.is_file() and p.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.bin", "*.pt")
        for p in mula_weights.rglob(pattern)
    )
    has_codec = codec_weights.exists() and any(
        p.is_file() and p.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.bin", "*.pt")
        for p in codec_weights.rglob(pattern)
    )
    generation_assets = all((HEARTMULA_CHECKPOINTS / name).is_file() for name in ("config.json", "gen_config.json", "tokenizer.json"))
    python_path = Path(HEARTMULA_PYTHON)
    if not python_path.is_absolute():
        python_path = Path.cwd() / python_path
    cuda_ok = False
    cuda_diagnostic = "HeartMuLa Python environment is not available."
    if python_path.is_file():
        cuda_ok, cuda_diagnostic = _run_probe([
            str(python_path), "-c",
            "import torch; print(torch.__version__); raise SystemExit(0 if torch.cuda.is_available() else 2)",
        ], timeout=20)
    ready = bool(script.is_file() and has_mula and has_codec and generation_assets and python_path.is_file() and cuda_ok)
    return {
        "ready": ready,
        "repo_ready": script.is_file(),
        "mula_weights_ready": has_mula,
        "codec_weights_ready": has_codec,
        "generation_assets_ready": generation_assets,
        "python_ready": python_path.is_file(),
        "cuda_available": cuda_ok,
        "cuda_diagnostic": cuda_diagnostic,
        "repo_path": str(HEARTMULA_REPO),
        "checkpoint_path": str(HEARTMULA_CHECKPOINTS),
        "python_path": str(python_path),
        "license": "Apache-2.0 (repository and model weights; verify model card at deployment time)",
        "not_ready_reason": None if ready else "Requires the official repository, generation config/tokenizer files, both checkpoint groups, its Python environment and CUDA-enabled PyTorch.",
    }


def _probe_separator() -> dict[str, Any]:
    ok, output = _run_probe([SEPARATOR_BIN, "--env_info"], timeout=20)
    cuda_provider_ready = "CUDAExecutionProvider available" in output
    torch_cuda_ok, torch_output = _run_probe([
        sys.executable, "-c",
        "import torch; print(torch.__version__); print(torch.cuda.is_available()); raise SystemExit(0 if torch.cuda.is_available() else 2)",
    ], timeout=20)
    model_path = SEPARATOR_MODEL_DIR / SEPARATOR_MODEL
    return {
        "ready": bool(ok and cuda_provider_ready and torch_cuda_ok and model_path.is_file()),
        "cli_ready": ok,
        "cuda_provider_ready": cuda_provider_ready,
        "torch_cuda_ready": torch_cuda_ok,
        "torch_cuda_diagnostic": torch_output[-500:],
        "model_ready": model_path.is_file(),
        "model_filename": SEPARATOR_MODEL,
        "model_path": str(model_path),
        "profiles": {
            "two_stem": {
                "enabled": True,
                "ready": bool(ok and cuda_provider_ready and torch_cuda_ok and model_path.is_file()),
                "license_note": "Review the exact BS-RoFormer checkpoint card and training-data provenance before commercial deployment.",
                **SEPARATOR_PROFILES["two_stem"],
            },
        },
        "diagnostic": output[-1000:],
    }



class GenerateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=140)
    prompt: str = Field(min_length=8, max_length=2500)
    lyrics: str = Field(default="", max_length=12000)
    dialect: str = Field(default="", max_length=80)
    maqam: str = Field(default="", max_length=80)
    rhythm: str = Field(default="", max_length=80)
    bpm: int | None = Field(default=None, ge=30, le=300)
    language: str = Field(default="unknown", min_length=2, max_length=12)
    voice: Literal["male", "female", "instrumental"] = "male"
    engine: Literal["auto", "acestep", "heartmula"] = "auto"
    adapter_id: str | None = None
    adapter_scale: float = Field(default=1.0, ge=0.0, le=1.0)
    duration_sec: int = Field(default=240, ge=10, le=600)
    task_type: Literal["text2music", "cover", "repaint", "complete"] = "text2music"
    src_audio_path: str | None = None
    repainting_start: float = Field(default=0.0, ge=0)
    repainting_end: float | None = Field(default=None, ge=0)
    audio_cover_strength: float = Field(default=0.8, ge=0.0, le=1.0)

    @field_validator("prompt")
    @classmethod
    def prompt_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A detailed musical prompt is required.")
        return value.strip()

    @field_validator("lyrics")
    @classmethod
    def normalize_lyrics(cls, value: str) -> str:
        return value.strip()


async def _create_ace_step_song(job_id: str, request: GenerateRequest) -> dict[str, Any]:
    if not _local_only_url(ACE_URL):
        raise RuntimeError("Remote ACE-Step endpoints are disabled. Configure a localhost or private Docker endpoint.")
    probe = await _probe_ace()
    if not probe.get("ready"):
        raise RuntimeError("ACE-Step is not ready: " + str(probe.get("error", "checkpoint not verified")))
    adapter_state = await _activate_ace_adapter(request.adapter_id, request.adapter_scale)
    vocal_text = "instrumental music only" if request.voice == "instrumental" else f"{request.voice} lead vocal"
    tags = ", ".join(x for x in [request.dialect, request.maqam, request.rhythm, vocal_text, f"{request.bpm} BPM" if request.bpm else ""] if x)
    prompt = f"{request.prompt}. Musical direction: {tags}. Do not imitate a named singer or reproduce a copyrighted recording."
    ace_vocal_languages = {
        "ar", "az", "bg", "bn", "ca", "cs", "da", "de", "el", "en", "es", "fa", "fi", "fr",
        "he", "hi", "hr", "ht", "hu", "id", "is", "it", "ja", "ko", "la", "lt", "ms", "ne",
        "nl", "no", "pa", "pl", "pt", "ro", "ru", "sa", "sk", "sr", "sv", "sw", "ta",
        "te", "th", "tl", "tr", "uk", "ur", "vi", "yue", "zh",
    }
    selected_language = request.language.casefold()
    vocal_language = selected_language if selected_language in ace_vocal_languages else "unknown"
    payload: dict[str, Any] = {
        "prompt": prompt,
        "lyrics": request.lyrics if request.voice != "instrumental" else "[Instrumental]",
        "audio_duration": float(request.duration_sec),
        "vocal_language": vocal_language,
        "model": ACE_MODEL,
        "thinking": True,
        "use_format": False,
        "instrumental": request.voice == "instrumental",
        "batch_size": 1,
    }
    if request.bpm:
        payload["bpm"] = request.bpm
    if request.task_type != "text2music":
        if not request.src_audio_path:
            raise RuntimeError("ACE-Step edit tasks require an uploaded source audio file.")
        source_path = Path(request.src_audio_path).resolve()
        try:
            source_path.relative_to(EDIT_INPUT_DIR.resolve())
        except ValueError as exc:
            raise RuntimeError("Source audio path is outside the isolated edit-input directory.") from exc
        if not source_path.is_file():
            raise RuntimeError("The source audio file is missing from the local worker.")
        payload.update({
            "task_type": request.task_type,
            "src_audio_path": str(source_path),
            "instruction": request.prompt,
            "audio_cover_strength": request.audio_cover_strength,
        })
        if request.task_type == "repaint":
            if request.repainting_end is not None and request.repainting_end <= request.repainting_start:
                raise RuntimeError("The repaint end time must be greater than the start time.")
            payload["repainting_start"] = request.repainting_start
            if request.repainting_end is not None:
                payload["repainting_end"] = request.repainting_end
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
        src = payload.pop("src_audio_path", None)
        if src:
            # ACE-Step rejects absolute paths outside its temp directory, so upload the source instead.
            form = {k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in payload.items()}
            auth = {k: v for k, v in _ace_headers().items() if k != "Content-Type"}
            with open(src, "rb") as audio_source:
                res = await client.post(f"{ACE_URL}/release_task", headers=auth, data=form,
                                        files={"src_audio": (Path(src).name, audio_source)})
        else:
            res = await client.post(f"{ACE_URL}/release_task", headers=_ace_headers(), json=payload)
        res.raise_for_status()
        body = res.json()
        nested = body.get("data") if isinstance(body, dict) else None
        task_id = (body.get("task_id") if isinstance(body, dict) else None) or (nested.get("task_id") if isinstance(nested, dict) else None)
        if not task_id:
            raise RuntimeError("ACE-Step did not return a task_id; generation was not accepted.")
        _job_update(job_id, "running", {"upstream_task_id": str(task_id), "engine": "ACE-Step 1.5"})
        deadline = time.monotonic() + JOB_TIMEOUT_SECONDS
        result_item: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            poll = await client.post(f"{ACE_URL}/query_result", headers=_ace_headers(), json={"task_id_list": [str(task_id)]})
            poll.raise_for_status()
            data = poll.json()
            rows = data.get("data", []) if isinstance(data, dict) else []
            if isinstance(rows, list) and rows:
                candidate = rows[0]
                if isinstance(candidate, dict):
                    status = int(candidate.get("status", 0) or 0)
                    if status == 2:
                        raise RuntimeError(str(candidate.get("error") or candidate.get("message") or "ACE-Step generation failed."))
                    if status == 1:
                        result_item = candidate
                        break
            await asyncio.sleep(POLL_SECONDS)
        if result_item is None:
            raise TimeoutError("ACE-Step generation exceeded the configured timeout.")
        file_url = result_item.get("file")
        if not file_url and isinstance(result_item.get("result"), str):
            try:
                inner = json.loads(result_item["result"])
                if isinstance(inner, list) and inner:
                    file_url = inner[0].get("file")
            except (ValueError, TypeError, AttributeError):
                pass
        if not isinstance(file_url, str) or not file_url:
            raise RuntimeError("ACE-Step reported success but did not provide a valid audio file.")
        parsed = urlparse(file_url)
        if parsed.scheme or parsed.netloc:
            if parsed.hostname not in {urlparse(ACE_URL).hostname, "127.0.0.1", "localhost"}:
                raise RuntimeError("ACE-Step returned an audio URL outside the local engine host; rejected.")
            audio_url = file_url
        else:
            audio_url = f"{ACE_URL}/{file_url.lstrip('/')}"
        if "?" in audio_url:
            audio_url = audio_url + "&download=1"
        else:
            audio_url = audio_url + "?download=1"
        audio = await client.get(audio_url, headers=_ace_headers())
        audio.raise_for_status()
        content_type = audio.headers.get("content-type", "audio/mpeg")
        suffix = ".wav" if "wav" in content_type else ".flac" if "flac" in content_type else ".mp3"
        output = OUTPUT_DIR / f"{job_id}{suffix}"
        output.write_bytes(audio.content)
    result = _validate_audio_output(output, request.duration_sec, "ACE-Step 1.5")
    result["adapter_id"] = request.adapter_id
    result["adapter_name"] = adapter_state.get("name", "Base ACE-Step model")
    result["adapter_weights_sha256"] = adapter_state.get("weights_sha256")
    result["adapter_loaded"] = bool(request.adapter_id)
    return result


async def _create_heartmula_song(job_id: str, request: GenerateRequest) -> dict[str, Any]:
    probe = _probe_heartmula()
    if not probe["ready"]:
        raise RuntimeError("HeartMuLa is not ready: its local code and/or model checkpoints are missing.")
    if request.duration_sec > 240:
        raise RuntimeError("HeartMuLa's published example defaults to four minutes; use ACE-Step for durations above 240 seconds unless a longer HeartMuLa limit has been validated on this server.")
    workdir = Path(tempfile.mkdtemp(prefix=f"naghm-{job_id}-", dir=str(DATA_DIR)))
    try:
        lyrics_file = workdir / "lyrics.txt"
        tags_file = workdir / "tags.txt"
        output_file = OUTPUT_DIR / f"{job_id}.mp3"
        lyrics_file.write_text(request.lyrics or "[Instrumental]", encoding="utf-8")
        tags = [request.prompt, request.language, request.dialect, request.maqam, request.rhythm, f"{request.bpm} BPM" if request.bpm else "", request.voice]
        tags_file.write_text(",".join(x.strip() for x in tags if x and x.strip()), encoding="utf-8")
        script = HEARTMULA_REPO / "examples" / "run_music_generation.py"
        python_path = Path(HEARTMULA_PYTHON)
        if not python_path.is_absolute():
            python_path = Path.cwd() / python_path
        cmd = [
            str(python_path), str(script),
            f"--model_path={HEARTMULA_CHECKPOINTS}",
            "--version=3B",
            f"--lyrics={lyrics_file}",
            f"--tags={tags_file}",
            f"--save_path={output_file}",
            f"--max_audio_length_ms={request.duration_sec * 1000}",
            "--lazy_load", "true",
            f"--cfg_scale={float(os.getenv('HEARTMULA_CFG_SCALE', '3.0'))}",
            f"--topk={int(os.getenv('HEARTMULA_TOPK', '50'))}",
            f"--temperature={float(os.getenv('HEARTMULA_TEMPERATURE', '1.0'))}",
            f"--mula_device={os.getenv('HEARTMULA_MULA_DEVICE', 'cuda')}",
            f"--codec_device={os.getenv('HEARTMULA_CODEC_DEVICE', 'cuda')}",
        ]
        env = os.environ.copy()
        _job_update(job_id, "running", {"engine": "HeartMuLa-oss-3B"})
        process: asyncio.subprocess.Process | None = None
        with (workdir / "heartmula.log").open("ab") as log_stream:
            process = await asyncio.create_subprocess_exec(
                *cmd, cwd=str(HEARTMULA_REPO), env=env,
                stdout=log_stream, stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                await asyncio.wait_for(process.wait(), timeout=JOB_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                await _terminate_process_group(process)
                raise TimeoutError("HeartMuLa generation exceeded the configured timeout; its complete subprocess group was terminated.")
            except asyncio.CancelledError:
                await _terminate_process_group(process)
                raise
        log_tail = (workdir / "heartmula.log").read_text(encoding="utf-8", errors="replace")[-3500:]
        if process.returncode != 0:
            raise RuntimeError("HeartMuLa process failed: " + log_tail[-3500:])
        if not output_file.is_file() or output_file.stat().st_size < 64_000:
            raise RuntimeError("HeartMuLa exited without creating a valid audio file.")
        return _validate_audio_output(output_file, request.duration_sec, "HeartMuLa-oss-3B")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_verified_stem_outputs(
    job_dir: Path,
    source: Path,
    source_duration_sec: float,
    expected_stems: int,
    profile: str,
    model_filename: str,
) -> list[dict[str, Any]]:
    """Verify the exact vocals/instrumental artifacts without excluding source-prefixed outputs."""
    expected_labels = {"vocals", "instrumental"} if expected_stems == 2 else set()
    outputs: list[dict[str, Any]] = []
    found_labels: set[str] = set()
    resolved_job_dir = job_dir.resolve()
    resolved_source = source.resolve()
    duration_tolerance = max(2.0, source_duration_sec * 0.02)

    for candidate in sorted(job_dir.glob("*.wav")):
        try:
            resolved_candidate = candidate.resolve(strict=True)
        except OSError:
            continue
        # Only skip the uploaded source itself. BS-RoFormer names its outputs
        # source_(Vocals).wav and source_(Instrumental).wav, so startswith('source') is unsafe.
        if resolved_candidate == resolved_source:
            continue
        if resolved_candidate.parent != resolved_job_dir or candidate.is_symlink() or not candidate.is_file():
            continue
        if candidate.stat().st_size < 4096:
            continue

        lowered = candidate.stem.casefold()
        label = "vocals" if "vocal" in lowered else "instrumental" if "instrumental" in lowered else ""
        if not label or label in found_labels:
            continue

        ok, info = _run_probe([
            "ffprobe", "-protocol_whitelist", "file", "-v", "error", "-show_entries", "format=duration",
            "-of", "json", str(candidate),
        ], timeout=30)
        if not ok:
            continue
        try:
            duration = float(json.loads(info)["format"]["duration"])
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            continue
        if not math.isfinite(duration) or abs(duration - source_duration_sec) > duration_tolerance:
            continue

        found_labels.add(label)
        outputs.append({
            "filename": candidate.name,
            "stem_type": label,
            "size_bytes": candidate.stat().st_size,
            "duration_sec": round(duration, 3),
            "sha256": _sha256_file(candidate),
        })

    if len(outputs) != expected_stems or (expected_labels and found_labels != expected_labels):
        raise RuntimeError(
            f"{model_filename} completed but produced verified stems {sorted(found_labels)}; "
            f"profile '{profile}' requires {sorted(expected_labels)} and duration within "
            f"±{duration_tolerance:.1f}s of the {source_duration_sec:.1f}s source. Nothing was published."
        )
    return outputs


def _validate_audio_output(path: Path, requested_duration: int, engine: str) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size < 64_000:
        raise RuntimeError(f"{engine} did not produce a non-empty audio output.")
    ok, details = _run_probe([
        "ffprobe", "-protocol_whitelist", "file", "-v", "error", "-show_entries", "format=duration,format_name",
        "-of", "json", str(path),
    ], timeout=30)
    if not ok:
        raise RuntimeError("The output exists but FFprobe could not decode it; it will not be marked as a completed song. " + details)
    try:
        metadata = json.loads(details)
        duration = float(metadata["format"]["duration"])
        fmt = str(metadata["format"].get("format_name", "unknown"))
    except Exception as exc:
        raise RuntimeError(f"Could not verify generated audio duration/format: {exc}") from exc
    minimum_acceptable = max(8.0, requested_duration * 0.70)
    if duration < minimum_acceptable:
        raise RuntimeError(f"Generated audio was unexpectedly short ({duration:.1f}s for a {requested_duration}s request; minimum accepted {minimum_acceptable:.1f}s).")
    return {
        "audio_filename": path.name,
        "audio_bytes": path.stat().st_size,
        "duration_sec": round(duration, 3),
        "format": fmt,
        "engine": engine,
        "sha256": _sha256_file(path),
        "requested_duration_sec": requested_duration,
    }


def _cleanup_audio_output(job_id: str) -> None:
    for suffix in ("mp3", "wav", "flac"):
        (OUTPUT_DIR / f"{job_id}.{suffix}").unlink(missing_ok=True)


async def _run_generation(job_id: str, request: GenerateRequest) -> None:
    async with engine_lock:
        if _training_gpu_busy():
            _job_update(job_id, "failed", error="Music GPU is reserved for ACE-Step training/preprocessing. Retry after the training run completes.")
            return
        _job_update(job_id, "running")
        try:
            engine = request.engine
            if request.task_type != "text2music" or request.adapter_id:
                engine = "acestep"
            if engine == "auto":
                ace = await _probe_ace()
                heart = _probe_heartmula()
                if request.duration_sec > 240:
                    if not ace.get("ready"):
                        raise RuntimeError("Requests longer than four minutes require a verified local ACE-Step model; it is not ready.")
                    engine = "acestep"
                elif ace.get("ready"):
                    engine = "acestep"
                elif heart.get("ready"):
                    engine = "heartmula"
                else:
                    raise RuntimeError("No local generation engine has verified model weights and a usable runtime.")
            if engine == "heartmula":
                result = await _create_heartmula_song(job_id, request)
            else:
                result = await _create_ace_step_song(job_id, request)
            _job_update(job_id, "succeeded", result)
        except Exception as exc:
            _cleanup_audio_output(job_id)
            _job_update(job_id, "failed", error=str(exc)[:4000])


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "naghm-local-music-worker", "time": _now()}


@app.get("/api/v1/engines")
async def engines(_: None = Depends(_auth)) -> dict[str, Any]:
    ace = await _probe_ace()
    return {
        "hardware": _torch_cuda_status(),
        "engines": {
            "acestep": {"type": "local_http", **ace},
            "heartmula": {"type": "local_python", **_probe_heartmula()},
            "separator": {"type": "audio-separator/BS-RoFormer", **_probe_separator()},
        },
        "training": {
            "cli_ready": _training_script_ready(),
            "busy": _training_gpu_busy(),
            "available_variants": [variant for variant in ACE_VARIANT_DIRS if _checkpoint_ready(variant)],
            "minimum_vram_gb": TRAINING_MIN_VRAM_GB,
        },
        "daily_song_limit": 5,
        "quota_timezone": "Asia/Riyadh",
        "verified_models_present": sum(bool(x.get("ready")) for x in [ace, _probe_heartmula(), _probe_separator()]),
        "server_time": _now(),
    }


@app.post("/api/v1/generate", status_code=202)
async def generate(request: GenerateRequest, _: None = Depends(_auth)) -> dict[str, Any]:
    if _training_gpu_busy():
        raise HTTPException(status_code=423, detail="ACE-Step training/preprocessing is using the local music GPU. Try again after it completes.")
    if request.voice != "instrumental" and len(request.lyrics) < 4:
        raise HTTPException(status_code=422, detail="Lyrics are required for a vocal song. Use instrumental mode for music without vocals.")
    job_id = str(uuid.uuid4())
    _job_insert(job_id, "generation", request.model_dump())
    asyncio.create_task(_run_generation(job_id, request))
    return {"job_id": job_id, "status": "queued", "engine_requested": request.engine, "duration_sec": request.duration_sec}


@app.post("/api/v1/edit", status_code=202)
async def edit_audio(
    file: UploadFile = File(...),
    title: str = Form(...),
    prompt: str = Form(...),
    lyrics: str = Form(default=""),
    dialect: str = Form(default=""),
    maqam: str = Form(default=""),
    rhythm: str = Form(default=""),
    bpm: int | None = Form(default=None),
    language: str = Form(default="unknown"),
    voice: Literal["male", "female", "instrumental"] = Form(default="male"),
    task_type: Literal["cover", "repaint", "complete"] = Form(default="cover"),
    repainting_start: float = Form(default=0.0),
    repainting_end: float | None = Form(default=None),
    audio_cover_strength: float = Form(default=0.8),
    _: None = Depends(_auth),
) -> dict[str, Any]:
    if _training_gpu_busy():
        raise HTTPException(status_code=423, detail="ACE-Step training/preprocessing is using the local music GPU. Try again after it completes.")
    if task_type == "complete" and not ("base" in ACE_MODEL.lower() and "sft" not in ACE_MODEL.lower()):
        raise HTTPException(status_code=409, detail="The configured XL-SFT model does not support Complete. Install and select an XL-Base model to enable this task.")
    ace = await _probe_ace()
    if not ace.get("ready"):
        raise HTTPException(status_code=503, detail="ACE-Step must have a verified local checkpoint before audio editing is enabled.")
    if len(title.strip()) < 2 or len(prompt.strip()) < 8:
        raise HTTPException(status_code=422, detail="A title and a detailed edit instruction are required.")
    if bpm is not None and not 30 <= bpm <= 300:
        raise HTTPException(status_code=422, detail="BPM must be between 30 and 300.")
    if not 0 <= audio_cover_strength <= 1:
        raise HTTPException(status_code=422, detail="Cover strength must be between 0 and 1.")
    if not math.isfinite(repainting_start) or repainting_start < 0:
        raise HTTPException(status_code=422, detail="Repaint start time must be a finite non-negative number.")
    if repainting_end is not None and (not math.isfinite(repainting_end) or repainting_end < 0):
        raise HTTPException(status_code=422, detail="Repaint end time must be a finite non-negative number.")
    if task_type == "repaint" and repainting_end is not None and repainting_end <= repainting_start:
        raise HTTPException(status_code=422, detail="Repaint end time must be greater than its start time.")
    if len(title.strip()) > 140 or len(prompt.strip()) > 2500 or len(lyrics) > 12000:
        raise HTTPException(status_code=422, detail="Title, prompt or lyrics exceed the supported length limits.")
    if any(len(value) > 80 for value in (dialect, maqam, rhythm)) or len(language) > 12:
        raise HTTPException(status_code=422, detail="Language or musical metadata exceeds the supported length limit.")
    ext = Path(file.filename or "audio.wav").suffix.lower()
    if ext not in {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus"}:
        raise HTTPException(status_code=415, detail="Unsupported audio format.")
    job_id = str(uuid.uuid4())
    job_dir = EDIT_INPUT_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=False)
    source = job_dir / f"source{ext}"
    size = 0
    try:
        with source.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"Source audio exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
                out.write(chunk)
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    finally:
        await file.close()
    if size < 1024:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="Source audio is empty or too small.")
    ok, ffprobe_info = _run_probe(["ffprobe", "-protocol_whitelist", "file", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(source)], timeout=30)
    if not ok:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=415, detail="Uploaded source audio could not be decoded by FFprobe.")
    try:
        source_duration = float(json.loads(ffprobe_info)["format"]["duration"])
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=415, detail="Uploaded source audio has no valid duration metadata.")
    if not 10 <= source_duration <= 600:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Source audio must be between 10 seconds and 10 minutes for ACE-Step editing.")
    if task_type == "repaint":
        if repainting_start >= source_duration:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise HTTPException(status_code=422, detail="Repaint start time must be inside the source audio duration.")
        if repainting_end is not None and repainting_end > source_duration:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise HTTPException(status_code=422, detail="Repaint end time cannot exceed the source audio duration.")
    try:
        request = GenerateRequest(
            title=title.strip(), prompt=prompt.strip(), lyrics=lyrics.strip(), dialect=dialect,
            maqam=maqam, rhythm=rhythm, bpm=bpm, language=language, voice=voice,
            engine="acestep", duration_sec=round(source_duration),
            task_type=task_type, src_audio_path=str(source.resolve()),
            repainting_start=repainting_start, repainting_end=repainting_end,
            audio_cover_strength=audio_cover_strength,
        )
    except ValidationError as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        first_error = exc.errors()[0].get("msg", "Invalid edit request.") if exc.errors() else "Invalid edit request."
        raise HTTPException(status_code=422, detail=str(first_error)) from exc
    _job_insert(job_id, "edit", request.model_dump())
    asyncio.create_task(_run_edit(job_id, request, job_dir))
    return {"job_id": job_id, "status": "queued", "engine_requested": "acestep", "task_type": task_type, "duration_sec": source_duration}


async def _run_edit(job_id: str, request: GenerateRequest, job_dir: Path) -> None:
    async with engine_lock:
        if _training_gpu_busy():
            _job_update(job_id, "failed", error="Music GPU is reserved for ACE-Step training/preprocessing. Retry after the training run completes.")
            shutil.rmtree(job_dir, ignore_errors=True)
            return
        _job_update(job_id, "running")
        try:
            result = await _create_ace_step_song(job_id, request)
            _job_update(job_id, "succeeded", result)
        except Exception as exc:
            _cleanup_audio_output(job_id)
            _job_update(job_id, "failed", error=str(exc)[:4000])
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: str, _: None = Depends(_auth)) -> dict[str, Any]:
    job = _job_get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    result = job.get("result") or {}
    audio_url = f"/api/v1/audio/{job_id}" if job["status"] == "succeeded" and result.get("audio_filename") else None
    return {"job_id": job_id, "kind": job["kind"], "status": job["status"], "error": job["error"], "result": result, "audio_url": audio_url}


@app.get("/api/v1/audio/{job_id}")
async def get_audio(job_id: str, _: None = Depends(_auth)) -> FileResponse:
    job = _job_get(job_id)
    if not job or job["status"] != "succeeded":
        raise HTTPException(status_code=404, detail="Completed audio not found.")
    filename = (job.get("result") or {}).get("audio_filename", "")
    if not re.fullmatch(r"[a-f0-9-]{36}\.(?:mp3|wav|flac)", filename):
        # Validate the job identifier rather than trusting a persisted path.
        raise HTTPException(status_code=404, detail="Audio file is missing or invalid.")
    path = OUTPUT_DIR / filename
    if not path.is_file() or path.resolve().parent != OUTPUT_DIR:
        raise HTTPException(status_code=404, detail="Audio file is missing.")
    media_type = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".flac": "audio/flac"}.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, filename=filename)


@app.post("/api/v1/stems/separate", status_code=202)
async def separate_stems(
    file: UploadFile = File(...),
    profile: Literal["two_stem"] = Form(default="two_stem"),
    _: None = Depends(_auth),
) -> dict[str, Any]:
    if _training_gpu_busy():
        raise HTTPException(status_code=423, detail="ACE-Step training/preprocessing is using the local music GPU. Try again after it completes.")
    probe = _probe_separator()
    if not probe["cli_ready"]:
        raise HTTPException(status_code=503, detail="audio-separator is not installed in the local worker environment.")
    profile_status = probe.get("profiles", {}).get(profile, {})
    if profile == "two_stem" and not profile_status.get("ready"):
        missing = []
        if not probe.get("model_ready"):
            missing.append("BS-RoFormer checkpoint")
        if not probe.get("cuda_provider_ready"):
            missing.append("ONNX Runtime CUDAExecutionProvider")
        if not probe.get("torch_cuda_ready"):
            missing.append("CUDA-enabled PyTorch in the worker environment")
        raise HTTPException(
            status_code=503,
            detail="BS-RoFormer is not production-ready: " + ", ".join(missing or ["separator environment validation"]) + ".",
        )
    ext = Path(file.filename or "audio.wav").suffix.lower()
    if ext not in {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus"}:
        raise HTTPException(status_code=415, detail="Unsupported audio format.")
    job_id = str(uuid.uuid4())
    job_dir = STEMS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    source = job_dir / f"source{ext}"
    size = 0
    hasher = hashlib.sha256()
    try:
        with source.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"Audio upload exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
                hasher.update(chunk)
                out.write(chunk)
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    finally:
        await file.close()
    if size < 1024:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="Audio file is empty or too small.")
    probe_ok, probe_info = _run_probe(["ffprobe", "-protocol_whitelist", "file", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(source)], timeout=30)
    if not probe_ok:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=415, detail="Uploaded audio could not be decoded by FFprobe.")
    try:
        decoded_duration = float(json.loads(probe_info)["format"]["duration"])
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=415, detail="Uploaded audio has no valid duration metadata.")
    if not 0.5 <= decoded_duration <= 7200:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Audio duration must be between 0.5 seconds and 2 hours.")
    selected = SEPARATOR_PROFILES[profile]
    payload = {
        "source_file": str(source), "source_sha256": hasher.hexdigest(),
        "original_name": file.filename or source.name, "profile": profile,
        "source_duration_sec": round(decoded_duration, 3),
        "model_filename": selected["model"], "expected_stems": selected["expected_stems"],
    }
    _job_insert(job_id, "separation", payload)
    asyncio.create_task(_run_separation(job_id, source, job_dir, profile))
    return {"job_id": job_id, "status": "queued", "profile": profile, "source_sha256": hasher.hexdigest()}


async def _run_separation(job_id: str, source: Path, job_dir: Path, profile: str) -> None:
    selected = SEPARATOR_PROFILES[profile]
    model_filename = str(selected["model"])
    expected_stems = int(selected["expected_stems"])
    async with engine_lock:
        if _training_gpu_busy():
            _job_update(job_id, "failed", error="Music GPU is reserved for ACE-Step training/preprocessing. Retry after the training run completes.")
            shutil.rmtree(job_dir, ignore_errors=True)
            source.unlink(missing_ok=True)
            return
        _job_update(job_id, "running")
        try:
            cmd = [
                SEPARATOR_BIN, str(source),
                "--model_filename", model_filename,
                "--model_file_dir", str(SEPARATOR_MODEL_DIR),
                "--output_dir", str(job_dir),
                "--output_format", "WAV",
            ]
            log_path = job_dir / "separator.log"
            with log_path.open("ab") as log_stream:
                process = await asyncio.create_subprocess_exec(
                    *cmd, stdout=log_stream, stderr=asyncio.subprocess.STDOUT,
                    start_new_session=True,
                )
                try:
                    await asyncio.wait_for(process.wait(), timeout=JOB_TIMEOUT_SECONDS)
                except asyncio.TimeoutError:
                    await _terminate_process_group(process)
                    raise TimeoutError("Stem separation exceeded the configured timeout; its complete subprocess group was terminated.")
                except asyncio.CancelledError:
                    await _terminate_process_group(process)
                    raise
            log = log_path.read_text(encoding="utf-8", errors="replace")[-6000:]
            if process.returncode != 0:
                raise RuntimeError("Neural separator failed: " + log)
            job_request = (_job_get(job_id) or {}).get("request", {})
            source_duration_sec = float(job_request.get("source_duration_sec") or 0)
            if not math.isfinite(source_duration_sec) or source_duration_sec <= 0:
                raise RuntimeError("Stored source duration is missing or invalid; stem outputs will not be published.")
            outputs = _collect_verified_stem_outputs(
                job_dir, source, source_duration_sec, expected_stems, profile, model_filename,
            )
            _job_update(job_id, "succeeded", {
                "stems": outputs, "model": model_filename, "profile": profile,
                "source_sha256": _job_get(job_id)["request"]["source_sha256"], "log_tail": log,
            })
        except Exception as exc:
            _job_update(job_id, "failed", error=str(exc)[:4000])
            shutil.rmtree(job_dir, ignore_errors=True)
        finally:
            source.unlink(missing_ok=True)


@app.get("/api/v1/stems/{job_id}/{filename}")
async def get_stem(job_id: str, filename: str, _: None = Depends(_auth)) -> FileResponse:
    if not re.fullmatch(r"[a-f0-9-]{36}", job_id) or not re.fullmatch(r"[A-Za-z0-9_. -]{1,180}\.wav", filename):
        raise HTTPException(status_code=400, detail="Invalid stem identifier.")
    job = _job_get(job_id)
    if not job or job["kind"] != "separation" or job["status"] != "succeeded":
        raise HTTPException(status_code=404, detail="Separated stem not found.")
    path = (STEMS_DIR / job_id / filename).resolve()
    if path.parent != (STEMS_DIR / job_id).resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Separated stem file is missing.")
    return FileResponse(path, media_type="audio/wav", filename=filename)


@app.delete("/api/v1/jobs/{job_id}")
async def delete_job(job_id: str, _: None = Depends(_auth)) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9-]{36}", job_id):
        raise HTTPException(status_code=400, detail="Invalid job identifier.")
    job = _job_get(job_id)
    if not job:
        return {"deleted": False}
    if job["status"] in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="A running worker job cannot be removed yet.")
    result = job.get("result") or {}
    audio_name = result.get("audio_filename")
    if isinstance(audio_name, str) and re.fullmatch(r"[a-f0-9-]{36}\.(?:mp3|wav|flac)", audio_name):
        (OUTPUT_DIR / audio_name).unlink(missing_ok=True)
    shutil.rmtree(STEMS_DIR / job_id, ignore_errors=True)
    shutil.rmtree(EDIT_INPUT_DIR / job_id, ignore_errors=True)
    with _db() as conn:
        conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    return {"deleted": True}


def _training_insert_run(
    run_id: str, dataset_id: str, phase: str, config: dict[str, Any],
    command: list[str], output_dir: Path, log_path: Path,
) -> None:
    now = _now()
    with _db() as conn:
        conn.execute(
            """INSERT INTO training_runs(
                id,dataset_id,phase,status,config_json,command_json,output_dir,log_path,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (run_id, dataset_id, phase, "queued", json.dumps(config, ensure_ascii=False),
             json.dumps(command), str(output_dir), str(log_path), now, now),
        )


def _training_update_run(run_id: str, status: str, *, pid: int | None = None,
                         exit_code: int | None = None, error: str | None = None) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE training_runs SET status=?,pid=COALESCE(?,pid),exit_code=?,error=?,updated_at=? WHERE id=?",
            (status, pid, exit_code, error, _now(), run_id),
        )


def _process_matches_managed_acestep(pid: int) -> bool:
    proc_dir = Path(f"/proc/{pid}")
    try:
        cmdline = (proc_dir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
        cwd = os.readlink(proc_dir / "cwd")
        return "acestep-api" in cmdline and Path(cwd).resolve() == ACESTEP_REPO
    except OSError:
        return False


def _process_is_alive(pid: int) -> bool:
    """Treat zombies as exited: they hold no CUDA context or GPU memory."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
        tail = raw[raw.rfind(")") + 2:].split()
        return bool(tail and tail[0] != "Z")
    except (OSError, IndexError):
        return False


def _live_process_group_members(pgid: int) -> list[int]:
    """List non-zombie processes in a process group; zombies hold no GPU allocations."""
    live: list[int] = []
    proc_root = Path("/proc")
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "stat").read_text(encoding="ascii")
            # comm may contain spaces and parentheses; fields after the last ')' start with state, ppid, pgrp.
            tail = raw[raw.rfind(")") + 2:].split()
            state = tail[0]
            group = int(tail[2])
            if group == pgid and state != "Z":
                live.append(int(entry.name))
        except (OSError, ValueError, IndexError):
            continue
    return live


async def _pause_acestep_for_training() -> bool:
    """Pause only the service launched by this project's managed launcher."""
    if not ACESTEP_SERVICE_MANAGED:
        current = await _probe_ace()
        if current.get("ready"):
            raise RuntimeError("ACE-Step is running but is not managed by scripts/start-local-services.sh. Enable the managed launcher or stop ACE-Step manually before training; no external process was touched.")
        return False
    try:
        pid = int(ACESTEP_API_PID_FILE.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        current = await _probe_ace()
        if current.get("ready"):
            raise RuntimeError("ACE-Step responds but its managed PID file is missing. Refusing to stop an unverified process; repair the managed service launcher before training.")
        return False
    if not _process_matches_managed_acestep(pid):
        current = await _probe_ace()
        if current.get("ready"):
            raise RuntimeError("ACE-Step is reachable but the stored PID does not identify this project's ACE-Step process. Refusing to kill an unverified process.")
        if _process_is_alive(pid):
            raise RuntimeError("The managed ACE-Step PID is alive but has not yet passed command-line and working-directory verification. Training is blocked; wait for service startup to settle and retry.")
        ACESTEP_API_PID_FILE.unlink(missing_ok=True)
        return False
    try:
        if os.getpgid(pid) != pid:
            raise RuntimeError("Managed ACE-Step PID is not the leader of its own process group; refusing unsafe termination.")
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        ACESTEP_API_PID_FILE.unlink(missing_ok=True)
        return False
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline and _live_process_group_members(pid):
        await asyncio.sleep(0.5)
    remaining = _live_process_group_members(pid)
    if remaining:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await asyncio.sleep(1)
    remaining = _live_process_group_members(pid)
    if remaining:
        raise RuntimeError(f"Managed ACE-Step process group did not stop (remaining PIDs: {remaining[:8]}); training was blocked to protect the GPU.")
    ACESTEP_API_PID_FILE.unlink(missing_ok=True)
    return True


async def _restart_acestep_after_training() -> None:
    if not ACESTEP_SERVICE_MANAGED:
        return
    if not ACESTEP_REPO.is_dir() or not ACESTEP_PYTHON.is_file():
        raise RuntimeError("Cannot restart ACE-Step: official checkout or its Python environment is missing.")
    current = await _probe_ace()
    if current.get("ready"):
        return
    ACESTEP_API_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACESTEP_API_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "ACESTEP_API_HOST": ACESTEP_API_HOST,
        "ACESTEP_API_PORT": str(ACESTEP_API_PORT),
        "ACESTEP_CONFIG_PATH": env.get("ACESTEP_CONFIG_PATH", ACE_MODEL),
        "ACESTEP_INIT_SERVICE": "true",
    })
    command = [
        "uv", "run", "acestep-api", "--host", ACESTEP_API_HOST,
        "--port", str(ACESTEP_API_PORT), "--config_path", ACE_MODEL,
        "--init_service", "true",
    ]
    with ACESTEP_API_LOG_FILE.open("ab") as log_stream:
        process = await asyncio.create_subprocess_exec(
            *command, cwd=str(ACESTEP_REPO), env=env,
            stdout=log_stream, stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    ACESTEP_API_PID_FILE.write_text(str(process.pid), encoding="ascii")
    deadline = time.monotonic() + 600
    last_error = "ACE-Step model has not finished loading."
    while time.monotonic() < deadline:
        if process.returncode is not None:
            last_error = f"ACE-Step process exited with code {process.returncode}."
            break
        status = await _probe_ace()
        if status.get("ready"):
            return
        last_error = str(status.get("error") or last_error)
        await asyncio.sleep(3)
    try:
        if process.returncode is None:
            os.killpg(process.pid, signal.SIGTERM)
            await asyncio.wait_for(process.wait(), timeout=10)
    except (ProcessLookupError, asyncio.TimeoutError):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    ACESTEP_API_PID_FILE.unlink(missing_ok=True)
    raise RuntimeError(f"ACE-Step failed to return to ready state after training: {last_error}. Review logs/acestep-api.log.")


async def _execute_training_run(run_id: str, command: list[str], phase: str,
                                dataset_id: str, output_dir: Path, log_path: Path,
                                model_variant: str | None = None) -> None:
    """Run the official ACE-Step CLI while safely releasing the inference GPU model."""
    async with engine_lock:
        _training_update_run(run_id, "running")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        process: asyncio.subprocess.Process | None = None
        ace_service_paused = False
        restore_managed_service = False
        try:
            ace_service_paused = await _pause_acestep_for_training()
            # A managed deployment must return to its running state even if ACE-Step was still booting/offline.
            restore_managed_service = ACESTEP_SERVICE_MANAGED
            with log_path.open("ab") as log_stream:
                log_stream.write((f"\n[{_now()}] Starting official ACE-Step {phase} command.\n").encode())
                log_stream.flush()
                process = await asyncio.create_subprocess_exec(
                    *command,
                    cwd=str(ACESTEP_REPO),
                    stdout=log_stream,
                    stderr=asyncio.subprocess.STDOUT,
                    start_new_session=True,
                )
                _training_processes[run_id] = process
                _training_update_run(run_id, "running", pid=process.pid)
                return_code = await process.wait()
                log_stream.write((f"\n[{_now()}] ACE-Step process exited with code {return_code}.\n").encode())
                log_stream.flush()
            existing = _training_run_row(run_id) or {}
            if existing.get("status") == "stopping":
                _training_update_run(run_id, "stopped", exit_code=return_code, error="Stopped by operator.")
                return
            if return_code != 0:
                _training_update_run(run_id, "failed", exit_code=return_code,
                                     error=f"Official ACE-Step {phase} process failed with exit code {return_code}. Review the run log.")
                return

            if phase == "preprocess":
                tensor_files = [p for p in output_dir.rglob("*.pt") if p.is_file() and not p.is_symlink() and p.stat().st_size > 1024]
                if not tensor_files:
                    _training_update_run(run_id, "failed", exit_code=return_code,
                                         error="ACE-Step preprocessing exited successfully but produced no verified .pt tensors.")
                    return
                with _db() as conn:
                    conn.execute(
                        "UPDATE training_datasets SET tensor_dir=?,tensor_variant=?,updated_at=? WHERE id=?",
                        (str(output_dir), model_variant, _now(), dataset_id),
                    )
            elif phase == "train":
                artifact = _verified_lora_artifact(output_dir)
                if artifact is None:
                    _training_update_run(
                        run_id, "failed", exit_code=return_code,
                        error="ACE-Step exited successfully, but the documented PEFT final/adapter_config.json and final/adapter_model.safetensors pair was not valid. The run is not published as a trained adapter.",
                    )
                    return
                record = _training_run_row(run_id) or {}
                dataset = _dataset_row(dataset_id) or {}
                manifest = {
                    "schema_version": 1,
                    "created_at": _now(),
                    "engine": "ACE-Step 1.5 Training V2 (official fixed trainer)",
                    "base_model_variant": model_variant,
                    "adapter_type": "lora",
                    "dataset_id": dataset_id,
                    "training_run_id": run_id,
                    "training_track_count": dataset.get("track_count"),
                    "training_data_hours": round(float(dataset.get("total_duration_sec", 0)) / 3600, 3),
                    "adapter_directory": artifact["adapter_directory"],
                    "adapter_verification": artifact,
                    "inference_activation": "Not automatically active in Naghm Studio: the pinned native ACE-Step REST API does not publish a documented LoRA selector. Use the official ACE-Step Gradio adapter loader or a future supported native REST loader; do not assume generation uses this adapter until activation is verified.",
                    "note": "Checkpoint presence does not establish dialect, pronunciation or music-quality accuracy. Evaluate against held-out, rights-cleared recordings before production use.",
                }
                (output_dir / "naghm-training-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                with _db() as conn:
                    current = conn.execute("SELECT config_json FROM training_runs WHERE id=?", (run_id,)).fetchone()
                    config = json.loads(current[0]) if current else {}
                    config.update({"adapter_verified": True, "adapter_verification": artifact, "adapter_type": "lora", "adapter_base_model": model_variant})
                    conn.execute("UPDATE training_runs SET config_json=?,output_dir=? WHERE id=?",
                                 (json.dumps(config, ensure_ascii=False), str(output_dir), run_id))
            _training_update_run(run_id, "succeeded", exit_code=return_code)
        except asyncio.CancelledError:
            if process and process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            _training_update_run(run_id, "stopped", error="Training monitor was cancelled.")
            raise
        except Exception as exc:
            _training_update_run(run_id, "failed", exit_code=process.returncode if process else None,
                                 error=str(exc)[:2000])
        finally:
            _training_processes.pop(run_id, None)
            if restore_managed_service:
                try:
                    await _restart_acestep_after_training()
                except Exception as exc:
                    with _db() as conn:
                        current = conn.execute("SELECT config_json FROM training_runs WHERE id=?", (run_id,)).fetchone()
                        config = json.loads(current[0]) if current else {}
                        config["acestep_restart_warning"] = str(exc)[:1200]
                        conn.execute("UPDATE training_runs SET config_json=?,updated_at=? WHERE id=?",
                                     (json.dumps(config, ensure_ascii=False), _now(), run_id))
                    with log_path.open("ab") as log_stream:
                        log_stream.write((f"\n[{_now()}] WARNING: {exc}\n").encode())


def _verified_lora_artifact(output_dir: Path) -> dict[str, Any] | None:
    """Return only the documented PEFT LoRA final artifact; never count optimizer state as weights."""
    adapter_dir = output_dir / "final"
    config_file = adapter_dir / "adapter_config.json"
    weights_file = adapter_dir / "adapter_model.safetensors"
    if not (config_file.is_file() and not config_file.is_symlink()
            and weights_file.is_file() and not weights_file.is_symlink()
            and config_file.stat().st_size > 20 and weights_file.stat().st_size > 1024):
        return None
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(config, dict) or str(config.get("peft_type", "")).upper() != "LORA":
        return None
    def digest_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    return {
        "adapter_directory": "final",
        "config_path": "final/adapter_config.json",
        "weights_path": "final/adapter_model.safetensors",
        "config_size_bytes": config_file.stat().st_size,
        "weights_size_bytes": weights_file.stat().st_size,
        "config_sha256": digest_file(config_file),
        "weights_sha256": digest_file(weights_file),
        "peft_type": "LORA",
        "rank": config.get("r"),
        "target_modules_count": len(config.get("target_modules", [])) if isinstance(config.get("target_modules"), list) else None,
    }

def _extract_training_zip(archive_path: Path, destination: Path) -> tuple[Path, Path]:
    destination.mkdir(parents=True, exist_ok=False)
    total_uncompressed = 0
    with zipfile.ZipFile(archive_path) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if not infos or len(infos) > MAX_TRAINING_ARCHIVE_FILES:
            raise ValueError(f"Archive must contain 1 to {MAX_TRAINING_ARCHIVE_FILES} files.")
        for info in infos:
            name = info.filename
            if not name or "\\" in name or "\x00" in name:
                raise ValueError("Archive contains an unsafe filename.")
            relative = Path(name)
            if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
                raise ValueError("Archive contains an absolute or traversal path.")
            if len(relative.parts) > 12:
                raise ValueError("Archive folder nesting is too deep.")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode) or stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
                raise ValueError("Archive contains a link or special filesystem object.")
            if info.flag_bits & 0x1:
                raise ValueError("Encrypted training archives are not supported.")
            total_uncompressed += int(info.file_size)
            if total_uncompressed > MAX_TRAINING_EXTRACTED_BYTES:
                raise ValueError("Expanded archive exceeds the configured training-data size limit.")
            if info.file_size > MAX_TRAINING_EXTRACTED_BYTES:
                raise ValueError("An archive member exceeds the training-data size limit.")
        if archive_path.stat().st_size and total_uncompressed / archive_path.stat().st_size > 250:
            raise ValueError("Archive compression ratio is too high; possible archive bomb.")

        for info in infos:
            relative = Path(info.filename)
            output = (destination / relative).resolve()
            output.relative_to(destination.resolve())
            output.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with archive.open(info, "r") as source, output.open("xb") as target:
                while chunk := source.read(1024 * 1024):
                    written += len(chunk)
                    if written > info.file_size:
                        raise ValueError("Archive member exceeded its declared size.")
                    target.write(chunk)
            if written != info.file_size:
                raise ValueError("Archive member size did not match its directory record.")
            output.chmod(0o600)

    manifests = [p for p in destination.rglob("manifest.csv") if p.is_file() and not p.is_symlink()]
    if len(manifests) != 1:
        raise ValueError("Training ZIP must contain exactly one manifest.csv next to or above its audio files.")
    return manifests[0], manifests[0].parent


def _canonical_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError, TypeError):
        return False


def _adapter_catalog_rows() -> list[dict[str, Any]]:
    """List only successful, on-disk, verified PEFT LoRA runs stored under this project."""
    with _db() as conn:
        rows = conn.execute(
            """SELECT r.id, r.dataset_id, r.output_dir, r.config_json, r.created_at,
                      d.name AS dataset_name
               FROM training_runs r
               JOIN training_datasets d ON d.id = r.dataset_id
               WHERE r.phase='train' AND r.status='succeeded'
               ORDER BY r.created_at DESC"""
        ).fetchall()

    adapters: list[dict[str, Any]] = []
    raw_adapter_root = MODEL_DIR / "adapters"
    if raw_adapter_root.is_symlink() or not raw_adapter_root.is_dir():
        return adapters
    adapter_root = raw_adapter_root.resolve(strict=True)

    for row in rows:
        run_id = str(row["id"])
        if not _canonical_uuid(run_id):
            continue
        try:
            raw_output_dir = Path(row["output_dir"])
            expected_raw_dir = raw_adapter_root / run_id
            if raw_output_dir != expected_raw_dir or raw_output_dir.is_symlink():
                continue
            output_dir = raw_output_dir.resolve(strict=True)
            if output_dir != adapter_root / run_id:
                continue
            output_dir.relative_to(adapter_root)
        except (OSError, ValueError, TypeError):
            continue
        artifact = _verified_lora_artifact(output_dir)
        if not artifact:
            continue
        try:
            config = json.loads(row["config_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(config, dict) or config.get("adapter_type", "lora") != "lora":
            continue
        model_variant = str(config.get("model_variant") or "")
        if model_variant not in ACE_VARIANT_DIRS:
            continue
        adapters.append({
            "id": run_id,
            "name": str(row["dataset_name"] or f"Trained ACE-Step adapter {run_id[:8]}"),
            "model_variant": model_variant,
            "created_at": str(row["created_at"]),
            "weights_sha256": artifact["weights_sha256"],
            "rank": artifact.get("rank"),
        })
    return adapters


def _resolve_trained_adapter(adapter_id: str) -> dict[str, Any]:
    if not _canonical_uuid(adapter_id):
        raise RuntimeError("Invalid trained adapter ID.")
    with _db() as conn:
        row = conn.execute(
            """SELECT r.id, r.dataset_id, r.output_dir, r.config_json, r.status,
                      d.name AS dataset_name
               FROM training_runs r
               JOIN training_datasets d ON d.id = r.dataset_id
               WHERE r.id=? AND r.phase='train'""",
            (adapter_id,),
        ).fetchone()
    if not row or row["status"] != "succeeded":
        raise RuntimeError("The selected trained adapter does not exist or its training run did not succeed.")

    try:
        raw_adapter_root = MODEL_DIR / "adapters"
        raw_output_dir = Path(row["output_dir"])
        expected_raw_dir = raw_adapter_root / adapter_id
        if raw_adapter_root.is_symlink() or raw_output_dir != expected_raw_dir or raw_output_dir.is_symlink():
            raise ValueError("unexpected adapter output path")
        expected_root = raw_adapter_root.resolve(strict=True)
        output_dir = raw_output_dir.resolve(strict=True)
        if output_dir != expected_root / adapter_id:
            raise ValueError("unexpected resolved adapter output path")
        output_dir.relative_to(expected_root)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError("The selected adapter path is missing or outside the private model adapter directory.") from exc

    artifact = _verified_lora_artifact(output_dir)
    if not artifact:
        raise RuntimeError("The selected adapter is not a verified PEFT LoRA artifact. Both adapter_config.json and adapter_model.safetensors are required.")
    try:
        config = json.loads(row["config_json"])
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The selected adapter has invalid training metadata.") from exc
    if not isinstance(config, dict) or config.get("adapter_type", "lora") != "lora":
        raise RuntimeError("Only verified PEFT LoRA adapters are supported for ACE-Step inference.")
    model_variant = str(config.get("model_variant") or "")
    if model_variant not in ACE_VARIANT_DIRS:
        raise RuntimeError("The selected adapter does not declare a supported ACE-Step base model variant.")

    raw_adapter_dir = output_dir / "final"
    if raw_adapter_dir.is_symlink():
        raise RuntimeError("The selected adapter directory must not be a symbolic link.")
    adapter_dir = raw_adapter_dir.resolve(strict=True)
    if adapter_dir.parent != output_dir:
        raise RuntimeError("The selected adapter directory failed path validation.")
    weights_path = adapter_dir / "adapter_model.safetensors"
    config_path = adapter_dir / "adapter_config.json"
    if not weights_path.is_file() or weights_path.is_symlink() or not config_path.is_file() or config_path.is_symlink():
        raise RuntimeError("The selected adapter files are missing or invalid.")
    return {
        "id": adapter_id,
        "name": str(row["dataset_name"] or f"Trained ACE-Step adapter {adapter_id[:8]}"),
        "model_variant": model_variant,
        "output_dir": output_dir,
        "adapter_dir": adapter_dir,
        "weights_path": weights_path,
        "weights_sha256": artifact["weights_sha256"],
    }


def _normalize_ace_variant(value: str) -> str:
    normalized = value.strip().casefold().replace("\\", "/").rstrip("/").split("/")[-1]
    normalized = normalized.removeprefix("acestep-v15-")
    return normalized.replace("-", "_")


def _ace_adapter_status_data(payload: Any) -> dict[str, Any]:
    """Normalize the pinned ACE-Step REST LoRA status response."""
    data = payload
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]
    if not isinstance(data, dict):
        raise RuntimeError("ACE-Step returned an invalid LoRA status response.")

    loaded_names: set[str] = set()
    for key in ("adapters", "loaded_adapters", "adapter_names"):
        values = data.get(key)
        if isinstance(values, list):
            for value in values:
                if isinstance(value, str):
                    loaded_names.add(value)
                elif isinstance(value, dict):
                    name = value.get("adapter_name") or value.get("name") or value.get("id")
                    if isinstance(name, str):
                        loaded_names.add(name)
    for key in ("active_adapter", "adapter_name"):
        value = data.get(key)
        if isinstance(value, str) and value:
            loaded_names.add(value)

    raw_scales = data.get("scales")
    scales: dict[str, float] = {}
    if isinstance(raw_scales, dict):
        for key, value in raw_scales.items():
            if isinstance(key, str) and isinstance(value, (int, float)) and math.isfinite(float(value)):
                scales[key] = float(value)

    lora_path = data.get("lora_path") or data.get("adapter_path")
    lora_loaded = bool(data.get("lora_loaded", data.get("loaded", bool(loaded_names))))
    use_lora = bool(data.get("use_lora", data.get("active", data.get("enabled", lora_loaded))))
    return {
        "loaded_names": loaded_names,
        "lora_loaded": lora_loaded,
        "use_lora": use_lora,
        "lora_path": str(lora_path) if isinstance(lora_path, str) else None,
        "scales": scales,
    }


async def _ace_lora_status(client: httpx.AsyncClient) -> dict[str, Any] | None:
    response = await client.get(f"{ACE_URL}/v1/lora/status", headers=_ace_headers())
    if response.status_code in {404, 405, 501}:
        return None
    response.raise_for_status()
    return _ace_adapter_status_data(response.json())


async def _restart_managed_ace_cleanly() -> None:
    """Restart only this project's managed ACE-Step process to clear all in-memory LoRA modules."""
    if not ACESTEP_SERVICE_MANAGED:
        raise RuntimeError(
            "Switching trained adapters requires ACESTEP_SERVICE_MANAGED=1 and the project launcher. "
            "The worker will not restart or signal an unmanaged ACE-Step process."
        )
    await _pause_acestep_for_training()
    await _restart_acestep_after_training()


async def _activate_ace_adapter(adapter_id: str | None, scale: float = 1.0) -> dict[str, Any]:
    """Load exactly one verified adapter and confirm its active scale before /release_task."""
    if not 0.0 <= float(scale) <= 1.0:
        raise RuntimeError("ACE-Step LoRA scale must be between 0.0 and 1.0.")
    selected: dict[str, Any] | None = _resolve_trained_adapter(adapter_id) if adapter_id else None
    if selected:
        configured_variant = _normalize_ace_variant(ACE_MODEL)
        selected_variant = _normalize_ace_variant(selected["model_variant"])
        if configured_variant != selected_variant:
            raise RuntimeError(
                f"The selected adapter was trained for '{selected['model_variant']}', but the running ACE-Step base model is '{ACE_MODEL}'. "
                "Select an adapter trained against the configured base checkpoint."
            )

    client = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
    try:
        status = await _ace_lora_status(client)
        if status is None:
            if selected:
                raise RuntimeError(
                    "The installed ACE-Step REST service does not expose /v1/lora/status. "
                    "Trained-adapter inference is unavailable until the pinned ACE-Step REST routes are installed."
                )
            return {"id": None, "name": "Base ACE-Step model", "weights_sha256": None, "loaded": False}

        expected_id = selected["id"] if selected else None
        active_matches = bool(
            selected
            and status["loaded_names"] == {expected_id}
            and status["lora_loaded"]
            and status["use_lora"]
        )
        clean_base = not selected and not status["lora_loaded"] and not status["loaded_names"] and not status["lora_path"]

        if not active_matches and not clean_base and (status["lora_loaded"] or status["loaded_names"] or status["lora_path"]):
            # The pinned upstream unload implementation can leave adapter state attached
            # to the decoder. Restart only the process this application owns.
            await client.aclose()
            await _restart_managed_ace_cleanly()
            client = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
            status = await _ace_lora_status(client)
            if status is None:
                raise RuntimeError("ACE-Step restarted but its LoRA status endpoint is unavailable.")
            if status["lora_loaded"] or status["loaded_names"] or status["lora_path"]:
                raise RuntimeError("ACE-Step restarted but still reports a loaded adapter; generation was blocked to prevent model contamination.")

        if not selected:
            return {"id": None, "name": "Base ACE-Step model", "weights_sha256": None, "loaded": False}

        if not active_matches:
            load_response = await client.post(
                f"{ACE_URL}/v1/lora/load",
                headers=_ace_headers(),
                json={"lora_path": str(selected["adapter_dir"]), "adapter_name": selected["id"]},
            )
            if load_response.status_code in {404, 405, 501}:
                raise RuntimeError("The installed ACE-Step service does not expose the /v1/lora/load endpoint required for adapter inference.")
            load_response.raise_for_status()

        scale_response = await client.post(
            f"{ACE_URL}/v1/lora/scale",
            headers=_ace_headers(),
            json={"scale": float(scale), "adapter_name": selected["id"]},
        )
        if scale_response.status_code in {404, 405, 501}:
            raise RuntimeError("The installed ACE-Step service does not expose /v1/lora/scale; the selected adapter cannot be configured safely.")
        scale_response.raise_for_status()

        toggle_response = await client.post(
            f"{ACE_URL}/v1/lora/toggle",
            headers=_ace_headers(),
            json={"use_lora": True},
        )
        if toggle_response.status_code in {404, 405, 501}:
            raise RuntimeError("The installed ACE-Step service does not expose /v1/lora/toggle; the selected adapter cannot be activated safely.")
        toggle_response.raise_for_status()

        verified: dict[str, Any] | None = None
        for attempt in range(5):
            current = await _ace_lora_status(client)
            if current is None:
                break
            confirmed_scale = current["scales"].get(selected["id"])
            scale_matches = confirmed_scale is not None and abs(confirmed_scale - float(scale)) <= 1e-6
            if (
                current["loaded_names"] == {selected["id"]}
                and current["lora_loaded"]
                and current["use_lora"]
                and scale_matches
            ):
                verified = current
                break
            if attempt < 4:
                await asyncio.sleep(0.4)
        if verified is None:
            raise RuntimeError(
                "ACE-Step did not confirm exactly the requested LoRA adapter, enabled at the requested scale. "
                "No generation task was submitted."
            )
    finally:
        await client.aclose()

    return {
        "id": selected["id"],
        "name": selected["name"],
        "weights_sha256": selected["weights_sha256"],
        "loaded": True,
        "scale": float(scale),
    }


@app.get("/api/v1/adapters")
async def list_trained_adapters(_: None = Depends(_auth)) -> dict[str, Any]:
    adapters = _adapter_catalog_rows()
    inference_supported = False
    status_note = "ACE-Step is not ready or its REST LoRA status endpoint is unavailable."
    client = httpx.AsyncClient(timeout=8.0, follow_redirects=False)
    try:
        status = await _ace_lora_status(client)
        inference_supported = status is not None
        status_note = (
            "The pinned ACE-Step REST LoRA API is available. Trained adapters can be selected for generation."
            if inference_supported else
            "The running ACE-Step REST service does not expose the required LoRA status endpoint."
        )
    except Exception as exc:
        status_note = f"ACE-Step LoRA capability check failed: {str(exc)[:240]}"
    finally:
        await client.aclose()
    return {
        "adapters": adapters,
        "inference_api_supported": inference_supported,
        "base_model": ACE_MODEL,
        "note": status_note,
    }


@app.get("/api/v1/training/system")
async def training_system(_: None = Depends(_auth)) -> dict[str, Any]:
    hardware = _ace_training_hardware()
    shared_assets = _ace_training_shared_assets_status()
    available_variants = [variant for variant in ACE_VARIANT_DIRS if _checkpoint_ready(variant)]
    client = httpx.AsyncClient(timeout=8.0, follow_redirects=False)
    try:
        adapter_status = await _ace_lora_status(client)
        adapter_api_supported = adapter_status is not None
    except Exception:
        adapter_api_supported = False
    finally:
        await client.aclose()
    return {
        "training_cli_ready": _training_script_ready(),
        "ace_step_repo_ready": ACESTEP_REPO.is_dir(),
        "ace_step_python_ready": ACESTEP_PYTHON.is_file(),
        "checkpoints_root_ready": ACESTEP_CHECKPOINTS_ROOT.is_dir(),
        "shared_preprocessing_assets": shared_assets,
        "available_model_variants": available_variants,
        "hardware": hardware,
        "minimum_vram_gb": TRAINING_MIN_VRAM_GB,
        "recommended_vram_gb": 20,
        "training_busy": _training_gpu_busy(),
        "ace_service_managed": ACESTEP_SERVICE_MANAGED,
        "ace_service_pid_file_configured": ACESTEP_API_PID_FILE.parent.is_dir(),
        "training_cli_contract_verified": _training_script_ready(),
        "xl_training_alias_ready": {variant: _checkpoint_ready(variant) for variant in ACE_VARIANT_DIRS if variant.startswith("xl_")},
        "supported_adapters": ["lora"],
        "adapter_inference_api_supported": adapter_api_supported,
        "adapter_activation_note": "The worker verifies both PEFT files, base-model compatibility, the pinned ACE-Step LoRA REST state, and the selected adapter's enabled scale before submitting a generation task.",
        "training_engine": "ACE-Step 1.5 official Training V2 fixed CLI",
        "not_trainable_here": {
            "heartmula": "The current supported project integration is inference only; no maintained official fine-tuning workflow is integrated.",
            "bs_roformer": "Source-separation inference only; it is not a song-generation or dialect-training engine.",
        },
    }


@app.get("/api/v1/training/datasets")
async def list_training_datasets(_: None = Depends(_auth)) -> dict[str, Any]:
    with _db() as conn:
        rows = conn.execute("SELECT * FROM training_datasets ORDER BY created_at DESC").fetchall()
    return {"datasets": [{
        "id": row["id"], "name": row["name"], "track_count": row["track_count"],
        "total_duration_sec": row["total_duration_sec"], "tensor_ready": bool(row["tensor_dir"]),
        "tensor_variant": row["tensor_variant"], "created_at": row["created_at"],
    } for row in rows]}


@app.post("/api/v1/training/datasets/import", status_code=201)
async def import_training_dataset(
    archive: UploadFile = File(...),
    name: str = Form(default="My music dataset"),
    _: None = Depends(_auth),
) -> dict[str, Any]:
    if _training_gpu_busy():
        raise HTTPException(status_code=423, detail="Training or preprocessing is active. Import can be retried when the GPU is idle.")
    if not (archive.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=415, detail="Upload one ZIP archive containing manifest.csv and the referenced audio files.")
    dataset_id = str(uuid.uuid4())
    dataset_root = TRAINING_DATASETS_DIR / dataset_id
    archive_temp = TRAINING_ROOT / f"{dataset_id}.upload.zip"
    size = 0
    try:
        with archive_temp.open("xb") as target:
            while chunk := await archive.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_TRAINING_ARCHIVE_BYTES:
                    raise HTTPException(status_code=413, detail=f"Training ZIP exceeds {MAX_TRAINING_ARCHIVE_BYTES // (1024**3)} GB.")
                target.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="Training ZIP is empty.")
        source_root = dataset_root / "source"
        try:
            manifest_path, audio_root = _extract_training_zip(archive_temp, source_root)
        except (zipfile.BadZipFile, ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=f"Training ZIP could not be safely imported: {exc}") from exc

        prepared_dir = dataset_root / "ace-step-annotated"
        audit_path = dataset_root / "validated-manifest.jsonl"
        validator = PROJECT_ROOT / "scripts" / "validate-training-manifest.py"
        command = [
            sys.executable, str(validator), "--audio-root", str(audio_root),
            "--csv", str(manifest_path), "--output", str(audit_path),
            "--ace-output-dir", str(prepared_dir),
        ]
        result = await asyncio.to_thread(subprocess.run, command, capture_output=True, text=True, timeout=1800, check=False)
        if result.returncode != 0:
            shutil.rmtree(dataset_root, ignore_errors=True)
            details = (result.stderr or result.stdout or "Manifest validation failed.")[-5000:]
            raise HTTPException(status_code=422, detail=details)
        rows = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not rows:
            shutil.rmtree(dataset_root, ignore_errors=True)
            raise HTTPException(status_code=422, detail="No approved tracks were found in the training dataset.")
        total_duration = sum(float(row["duration_sec"]) for row in rows)
        now = _now()
        with _db() as conn:
            conn.execute(
                """INSERT INTO training_datasets(id,name,source_dir,prepared_dir,audit_manifest,track_count,total_duration_sec,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (dataset_id, _safe_dataset_name(name), str(source_root), str(prepared_dir), str(audit_path),
                 len(rows), total_duration, now, now),
            )
        return {
            "dataset": {
                "id": dataset_id, "name": _safe_dataset_name(name), "track_count": len(rows),
                "total_duration_sec": round(total_duration, 2), "tensor_ready": False,
            },
            "validation": "passed",
            "ace_step_dataset_ready": True,
            "message": "Audio, lyrics, caption and rights metadata validated. The next step is official ACE-Step tensor preprocessing; no model weights have been trained yet.",
        }
    except HTTPException:
        raise
    except subprocess.TimeoutExpired as exc:
        shutil.rmtree(dataset_root, ignore_errors=True)
        raise HTTPException(status_code=504, detail="Training manifest validation exceeded 30 minutes.") from exc
    except Exception as exc:
        shutil.rmtree(dataset_root, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Training dataset import failed: {exc}") from exc
    finally:
        archive_temp.unlink(missing_ok=True)
        await archive.close()


@app.post("/api/v1/training/preprocess", status_code=202)
async def preprocess_training_dataset(payload: dict[str, Any], _: None = Depends(_auth)) -> dict[str, Any]:
    dataset_id = str(payload.get("dataset_id", ""))
    variant = str(payload.get("model_variant", "xl_sft"))
    max_duration = payload.get("max_duration", 240)
    if not re.fullmatch(r"[a-f0-9-]{36}", dataset_id):
        raise HTTPException(status_code=422, detail="Invalid training dataset identifier.")
    if variant not in ACE_VARIANT_DIRS:
        raise HTTPException(status_code=422, detail="Invalid ACE-Step model variant.")
    try:
        max_duration = float(max_duration)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Maximum training duration must be a number.") from exc
    if not 10 <= max_duration <= 600:
        raise HTTPException(status_code=422, detail="Training maximum duration must be between 10 and 600 seconds.")
    dataset = _dataset_row(dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Training dataset not found.")
    prepared_dir = Path(dataset["prepared_dir"]).resolve()
    dataset_json_path = prepared_dir / "dataset.json"
    if not prepared_dir.is_dir() or not dataset_json_path.is_file():
        raise HTTPException(status_code=409, detail="ACE-Step Training V2 dataset.json is missing. Re-import the training ZIP to rebuild the official metadata manifest.")
    try:
        dataset_payload = json.loads(dataset_json_path.read_text(encoding="utf-8"))
        metadata = dataset_payload.get("metadata") if isinstance(dataset_payload, dict) else None
        samples = dataset_payload.get("samples") if isinstance(dataset_payload, dict) else None
        if not isinstance(metadata, dict) or not isinstance(samples, list):
            raise ValueError("expected the official metadata/samples object")
        if len(samples) != int(dataset.get("track_count", 0)) or metadata.get("num_samples") != len(samples):
            raise ValueError("sample count mismatch")
        seen_audio: set[str] = set()
        for sample in samples:
            if not isinstance(sample, dict):
                raise ValueError("sample record must be an object")
            caption, lyrics, audio_path = sample.get("caption"), sample.get("lyrics"), sample.get("audio_path")
            if not isinstance(caption, str) or not caption.strip() or not isinstance(lyrics, str) or not lyrics.strip():
                raise ValueError("sample is missing a non-empty caption or lyrics field")
            if not isinstance(audio_path, str) or not audio_path.strip():
                raise ValueError("sample is missing audio_path")
            relative_audio = Path(audio_path)
            if relative_audio.is_absolute() or any(part in {"", ".", ".."} for part in relative_audio.parts):
                raise ValueError("sample audio_path must be a safe relative path")
            audio_candidate = prepared_dir / relative_audio
            if audio_candidate.is_symlink():
                raise ValueError("sample audio_path cannot reference a symbolic link")
            audio = audio_candidate.resolve()
            audio.relative_to(prepared_dir)
            if not audio.is_file():
                raise ValueError("sample audio file is missing")
            if str(relative_audio) in seen_audio:
                raise ValueError("two dataset samples reference the same audio file")
            seen_audio.add(str(relative_audio))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=f"Training dataset JSON failed its preflight validation: {exc}") from exc
    if _training_gpu_busy() or engine_lock.locked():
        raise HTTPException(status_code=409, detail="The music GPU is busy. Wait until generation, editing, separation or another training phase finishes.")
    if not _training_script_ready():
        raise HTTPException(status_code=503, detail="Official ACE-Step Training V2 files or its dedicated Python environment are not installed.")
    if not _checkpoint_ready(variant):
        raise HTTPException(status_code=503, detail=f"The real ACE-Step checkpoint for '{variant}' is missing. Install its official weights first.")
    shared_assets = _ace_training_shared_assets_status()
    if not shared_assets["all_ready"]:
        missing = [name for name, ready in (("VAE config/weights", shared_assets["vae_ready"]),
                                             ("Qwen3 text encoder config/weights", shared_assets["text_encoder_ready"]),
                                             ("Qwen tokenizer", shared_assets["tokenizer_ready"])) if not ready]
        raise HTTPException(status_code=503, detail="ACE-Step preprocessing assets are incomplete: " + ", ".join(missing) + ". Re-run the official core-engine installer.")
    hardware = _require_training_hardware()
    run_id = str(uuid.uuid4())
    tensor_dir = TRAINING_DATASETS_DIR / dataset_id / "tensors" / variant
    if tensor_dir.exists():
        shutil.rmtree(tensor_dir)
    log_path = TRAINING_RUNS_DIR / f"{run_id}.log"
    command = _build_training_preprocess_command(variant, Path(dataset["prepared_dir"]), tensor_dir, max_duration)
    config = {"model_variant": variant, "max_duration": max_duration,
              "hardware_vram_gb": hardware.get("max_device_vram_gb"), "step": "official ACE-Step tensor preprocessing"}
    _training_insert_run(run_id, dataset_id, "preprocess", config, command, tensor_dir, log_path)
    task = asyncio.create_task(_execute_training_run(run_id, command, "preprocess", dataset_id, tensor_dir, log_path, variant))
    _training_tasks[run_id] = task
    task.add_done_callback(lambda _task, key=run_id: _training_tasks.pop(key, None))
    return {"run_id": run_id, "status": "queued", "phase": "preprocess", "model_variant": variant,
            "message": "Official ACE-Step preprocessing has been queued. It will create model-specific tensors from the validated audio and annotation files."}


@app.post("/api/v1/training/start", status_code=202)
async def start_training(payload: dict[str, Any], _: None = Depends(_auth)) -> dict[str, Any]:
    adapter_type = str(payload.get("adapter_type", "lora"))
    if adapter_type != "lora":
        raise HTTPException(status_code=422, detail="Only LoRA is enabled because it is the adapter format documented for ACE-Step inference. LoKR cannot be loaded by the standard ACE-Step inference path.")
    dataset_id = str(payload.get("dataset_id", ""))
    if not re.fullmatch(r"[a-f0-9-]{36}", dataset_id):
        raise HTTPException(status_code=422, detail="Invalid training dataset identifier.")
    dataset = _dataset_row(dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Training dataset not found.")
    if not dataset.get("tensor_dir") or not dataset.get("tensor_variant"):
        raise HTTPException(status_code=409, detail="Run official ACE-Step preprocessing before starting training.")
    variant = str(payload.get("model_variant", dataset["tensor_variant"]))
    if variant != dataset["tensor_variant"]:
        raise HTTPException(status_code=409, detail="The tensor dataset was preprocessed for a different base model. Re-run preprocessing for the selected variant.")
    if variant not in ACE_VARIANT_DIRS or not _checkpoint_ready(variant):
        raise HTTPException(status_code=503, detail="The selected ACE-Step base checkpoint is unavailable.")
    if not _training_script_ready():
        raise HTTPException(status_code=503, detail="The official ACE-Step Training V2 CLI contract is no longer available in the installed environment.")
    if _training_gpu_busy() or engine_lock.locked():
        raise HTTPException(status_code=409, detail="Another training or music GPU job is active.")
    hardware = _require_training_hardware()
    tensor_dir = Path(dataset["tensor_dir"]).resolve()
    try:
        tensor_dir.relative_to(TRAINING_ROOT)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Tensor dataset path escaped the private training data directory.") from exc
    tensor_files = [p for p in tensor_dir.rglob("*.pt") if p.is_file() and not p.is_symlink() and p.stat().st_size > 1024]
    if not tensor_files:
        raise HTTPException(status_code=409, detail="No verified ACE-Step tensor files exist. Re-run preprocessing.")
    if len(tensor_files) > 100000:
        raise HTTPException(status_code=413, detail="Tensor dataset contains too many files.")

    try:
        epochs = int(payload.get("epochs", 100))
        batch_size = int(payload.get("batch_size", 1))
        accumulation = int(payload.get("gradient_accumulation", 4))
        learning_rate = float(payload.get("learning_rate", 1e-4))
        seed = int(payload.get("seed", 42))
        save_every = int(payload.get("save_every", 10))
        rank = int(payload.get("rank", 32))
        alpha = int(payload.get("alpha", 64))
        dropout = float(payload.get("dropout", 0.05))
        offload_encoder = payload.get("offload_encoder", True)
        gradient_checkpointing = payload.get("gradient_checkpointing", True)
        if not isinstance(offload_encoder, bool) or not isinstance(gradient_checkpointing, bool):
            raise ValueError("boolean training flags must be JSON booleans")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid training parameter types.") from exc
    if not (1 <= epochs <= 2000 and 1 <= batch_size <= 4 and 1 <= accumulation <= 128):
        raise HTTPException(status_code=422, detail="Epoch, batch-size or gradient-accumulation setting is outside safe limits.")
    if not (1e-7 <= learning_rate <= 1e-3 and 0 <= seed <= 2**31 - 1 and 1 <= save_every <= 100):
        raise HTTPException(status_code=422, detail="Learning rate, seed or save interval is outside safe limits.")
    if not (1 <= rank <= 256 and 1 <= alpha <= 512 and 0 <= dropout <= 0.5):
        raise HTTPException(status_code=422, detail="LoRA rank/alpha/dropout is outside supported limits.")

    run_id = str(uuid.uuid4())
    output_dir = (MODEL_DIR / "adapters" / run_id).resolve()
    output_dir.relative_to(MODEL_DIR)
    log_path = TRAINING_RUNS_DIR / f"{run_id}.log"
    command = _build_training_lora_command(
        variant, tensor_dir, output_dir,
        {
            "epochs": epochs, "batch_size": batch_size, "gradient_accumulation": accumulation,
            "learning_rate": learning_rate, "seed": seed, "save_every": save_every,
            "rank": rank, "alpha": alpha, "dropout": dropout,
            "offload_encoder": offload_encoder, "gradient_checkpointing": gradient_checkpointing,
        },
        run_id,
    )
    config = {
        "model_variant": variant, "adapter_type": adapter_type, "epochs": epochs,
        "batch_size": batch_size, "gradient_accumulation": accumulation,
        "learning_rate": learning_rate, "seed": seed, "save_every": save_every,
        "rank": rank, "alpha": alpha, "dropout": dropout,
        "offload_encoder": offload_encoder, "gradient_checkpointing": gradient_checkpointing,
        "tensor_file_count": len(tensor_files), "hardware_vram_gb": hardware.get("max_device_vram_gb"),
    }
    _training_insert_run(run_id, dataset_id, "train", config, command, output_dir, log_path)
    task = asyncio.create_task(_execute_training_run(run_id, command, "train", dataset_id, output_dir, log_path, variant))
    _training_tasks[run_id] = task
    task.add_done_callback(lambda _task, key=run_id: _training_tasks.pop(key, None))
    return {"run_id": run_id, "status": "queued", "phase": "train", "model_variant": variant,
            "adapter_type": adapter_type, "message": "Official ACE-Step LoRA training has been queued. The PEFT adapter will be published only after both its config and weight files are verified."}


@app.get("/api/v1/training/runs")
async def list_training_runs(_: None = Depends(_auth)) -> dict[str, Any]:
    with _db() as conn:
        ids = [row[0] for row in conn.execute("SELECT id FROM training_runs ORDER BY created_at DESC LIMIT 30").fetchall()]
    return {"runs": [_training_run_row(run_id) for run_id in ids]}


@app.get("/api/v1/training/runs/{run_id}")
async def get_training_run(run_id: str, _: None = Depends(_auth)) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9-]{36}", run_id):
        raise HTTPException(status_code=400, detail="Invalid training run ID.")
    run = _training_run_row(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Training run not found.")
    return {"run": run}


@app.post("/api/v1/training/runs/{run_id}/stop")
async def stop_training_run(run_id: str, _: None = Depends(_auth)) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9-]{36}", run_id):
        raise HTTPException(status_code=400, detail="Invalid training run ID.")
    run = _training_run_row(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Training run not found.")
    if run["status"] not in {"queued", "running", "stopping"}:
        return {"stopped": False, "status": run["status"]}
    _training_update_run(run_id, "stopping")
    process = _training_processes.get(run_id)
    if process and process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), timeout=15)
        except asyncio.TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    else:
        _training_update_run(run_id, "stopped", error="Stopped before the subprocess started.")
        task = _training_tasks.get(run_id)
        if task:
            task.cancel()
    return {"stopped": True, "status": "stopping"}


@app.get("/api/v1/training/status")
async def training_status(_: None = Depends(_auth)) -> dict[str, Any]:
    return await list_training_runs()

