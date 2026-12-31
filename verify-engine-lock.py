#!/usr/bin/env python3
"""Verify immutable engine source/model pins against installed local assets."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
lock_path = root / "engines" / "engine-lock.json"
if not lock_path.is_file():
    print("Engine source/model lock is missing. Run scripts/install-engines-linux.sh first.")
    raise SystemExit(2)
lock = json.loads(lock_path.read_text(encoding="utf-8"))
failed = False
for name, entry in lock.get("repositories", {}).items():
    repo = root / "engines" / name
    expected = str(entry.get("commit", ""))
    if not (repo / ".git").is_dir() or not re.fullmatch(r"[0-9a-f]{40}", expected):
        print(f"FAIL {name}: checkout or immutable commit pin is missing")
        failed = True
        continue
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    ok = actual == expected
    print(f"{'OK' if ok else 'FAIL'} {name}: {actual} (expected {expected})")
    failed |= not ok

for key in ("HeartMuLaGen", "HeartMuLa3B", "HeartCodec"):
    entry = lock.get("models", {}).get(key, {})
    revision = str(entry.get("revision", "")) if isinstance(entry, dict) else ""
    ok = bool(entry.get("repo")) and bool(re.fullmatch(r"[0-9a-f]{40}", revision))
    print(f"{'OK' if ok else 'FAIL'} {key}: immutable Hugging Face revision {revision or '(missing)'}")
    failed |= not ok

separator = lock.get("models", {}).get("BS-RoFormer", {})
separator_path = root / "models" / "music" / "separator" / str(separator.get("file", ""))
expected_sha = str(separator.get("sha256", ""))
if not separator_path.is_file() or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
    print("FAIL BS-RoFormer: checkpoint or SHA-256 pin is missing")
    failed = True
else:
    digest = hashlib.sha256()
    with separator_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    actual_sha = digest.hexdigest()
    ok = actual_sha == expected_sha
    print(f"{'OK' if ok else 'FAIL'} BS-RoFormer SHA-256: {actual_sha}")
    failed |= not ok

# HeartMuLa's official CLI also requires generation config and tokenizer assets.
heart_root = root / "models" / "music" / "heartmula" / "ckpt"
for filename in ("config.json", "gen_config.json", "tokenizer.json"):
    candidate = heart_root / filename
    ok = candidate.is_file() and candidate.stat().st_size > 0
    print(f"{'OK' if ok else 'FAIL'} HeartMuLa generation asset: {filename}")
    failed |= not ok

# Verify installed HeartMuLa weight folders exist; model revisions above pin their source.
for folder in (
    root / "models" / "music" / "heartmula" / "ckpt" / "HeartMuLa-oss-3B",
    root / "models" / "music" / "heartmula" / "ckpt" / "HeartCodec-oss",
):
    exists = folder.is_dir() and any(
        asset.is_file() and asset.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.bin", "*.pt")
        for asset in folder.rglob(pattern)
    )
    print(f"{'OK' if exists else 'FAIL'} model assets: {folder.relative_to(root)}")
    failed |= not exists

# The ACE-Step official downloader creates the configured local model directories.
values = {}
env_file = root / ".env"
if env_file.is_file():
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
ace_dit = values.get("ACESTEP_CONFIG_PATH", values.get("ACESTEP_MODEL", "acestep-v15-xl-sft"))
ace_model = values.get("ACESTEP_MODEL", ace_dit)
ace_lm = values.get("ACESTEP_LM_MODEL_PATH", "acestep-5Hz-lm-1.7B")
ace_root = root / "models" / "music" / "acestep" / "checkpoints"
if ace_model != ace_dit:
    print(f"FAIL ACE-Step model/config mismatch: ACESTEP_MODEL={ace_model} ACESTEP_CONFIG_PATH={ace_dit}")
    failed = True
for model_name in (ace_dit, ace_lm):
    model_dir = ace_root / model_name
    has_weights = model_dir.is_dir() and any(
        file.is_file() and not file.is_symlink() and file.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.ckpt", "*.bin")
        for file in model_dir.rglob(pattern)
    )
    config_ok = model_name == ace_lm or (model_dir / "config.json").is_file()
    ok = has_weights and config_ok
    print(f"{'OK' if ok else 'FAIL'} ACE-Step checkpoint: {model_name} (weights={has_weights}, config={config_ok})")
    failed |= not ok

# Training V2 preprocessing must load the real shared audio VAE and Qwen text encoder.
for folder_name, needs_tokenizer in (("vae", False), ("Qwen3-Embedding-0.6B", True)):
    shared_dir = ace_root / folder_name
    config_ok = (shared_dir / "config.json").is_file()
    weights_ok = shared_dir.is_dir() and any(
        asset.is_file() and not asset.is_symlink() and asset.stat().st_size > 1024 * 1024
        for pattern in ("*.safetensors", "*.bin", "*.pt", "*.ckpt")
        for asset in shared_dir.rglob(pattern)
    )
    tokenizer_ok = (not needs_tokenizer) or any(
        (shared_dir / name).is_file() and (shared_dir / name).stat().st_size > 0
        for name in ("tokenizer.json", "tokenizer_config.json")
    )
    ok = config_ok and weights_ok and tokenizer_ok
    print(f"{'OK' if ok else 'FAIL'} ACE-Step shared preprocessing assets: {folder_name} (config={config_ok}, weights={weights_ok}, tokenizer={tokenizer_ok})")
    failed |= not ok

if ace_dit in {"acestep-v15-xl-turbo", "acestep-v15-xl-base", "acestep-v15-xl-sft"}:
    variant = {
        "acestep-v15-xl-turbo": "xl_turbo",
        "acestep-v15-xl-base": "xl_base",
        "acestep-v15-xl-sft": "xl_sft",
    }[ace_dit]
    alias = ace_root / variant
    alias_ok = alias.is_symlink() and alias.resolve() == (ace_root / ace_dit).resolve()
    silence_ok = (ace_root / "silence_latent.pt").is_file() or (ace_root / ace_dit / "silence_latent.pt").is_file()
    print(f"{'OK' if alias_ok else 'FAIL'} ACE-Step XL Training V2 alias: {variant}")
    print(f"{'OK' if silence_ok else 'FAIL'} ACE-Step XL silence latent for selected model")
    failed |= not alias_ok or not silence_ok

for relative, expected_hash in lock.get("dependency_lock_sha256", {}).items():
    candidate = root / relative
    if not candidate.is_file():
        print(f"FAIL dependency lock missing: {relative}")
        failed = True
        continue
    actual_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
    ok = actual_hash == expected_hash
    print(f"{'OK' if ok else 'FAIL'} dependency lock SHA-256: {relative}")
    failed |= not ok

cache_lock_path = root / "engines" / "huggingface-cache-lock.json"
if cache_lock_path.is_file():
    cache_lock = json.loads(cache_lock_path.read_text(encoding="utf-8"))
    hf_home = Path(cache_lock.get("hf_home", str(Path.home() / ".cache" / "huggingface")))
    for key, entry in cache_lock.get("repos", {}).items():
        snapshot = hf_home / entry.get("snapshot", "")
        ok = snapshot.is_dir() and re.fullmatch(r"[0-9a-f]{40}", str(entry.get("commit", ""))) is not None
        print(f"{'OK' if ok else 'FAIL'} HF cache ref: {key}")
        failed |= not ok
    if not cache_lock.get("repos") and not cache_lock.get("local_downloads"):
        print("WARN: Upstream ACE-Step downloader did not expose cache commit metadata; local checkpoint files are verified by presence only.")
else:
    print("WARN: Hugging Face cache lock is missing; rerun the installer to record available cache refs.")

# Verify each downloaded checkpoint/config file, not merely the immutable source revision.
asset_check = subprocess.run(
    [sys.executable, str(root / "scripts" / "hash-model-assets.py"), "--verify"],
    cwd=root, text=True, capture_output=True,
)
if asset_check.stdout:
    print(asset_check.stdout, end="")
if asset_check.stderr:
    print(asset_check.stderr, end="", file=sys.stderr)
failed |= asset_check.returncode != 0

raise SystemExit(1 if failed else 0)
