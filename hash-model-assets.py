#!/usr/bin/env python3
"""Create or verify a SHA-256 manifest for Naghm's installed model assets."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "models" / "music" / "checkpoint-sha256.json"
MODEL_SUFFIXES = {".safetensors", ".ckpt", ".bin", ".pt", ".pth", ".onnx", ".json", ".yaml", ".yml", ".model", ".vocab", ".txt"}
MIN_ASSET_BYTES = 64


def read_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def candidate_roots() -> list[tuple[str, Path]]:
    env = read_env_file()
    ace_root = Path(os.environ.get("ACESTEP_CHECKPOINTS_DIR", env.get("ACESTEP_CHECKPOINTS_DIR", "models/music/acestep/checkpoints")))
    if not ace_root.is_absolute():
        ace_root = (ROOT / ace_root).resolve()
    ace_model = os.environ.get("ACESTEP_CONFIG_PATH", env.get("ACESTEP_CONFIG_PATH", env.get("ACESTEP_MODEL", "acestep-v15-xl-sft")))
    ace_lm = os.environ.get("ACESTEP_LM_MODEL_PATH", env.get("ACESTEP_LM_MODEL_PATH", "acestep-5Hz-lm-1.7B"))
    return [
        ("acestep-turbo-core", ace_root / "acestep-v15-turbo"),
        ("acestep-selected", ace_root / ace_model),
        ("acestep-language-model", ace_root / ace_lm),
        ("heartmula-generation-assets", ROOT / "models/music/heartmula/ckpt"),
        ("heartmula-3b", ROOT / "models/music/heartmula/ckpt/HeartMuLa-oss-3B"),
        ("heartcodec", ROOT / "models/music/heartmula/ckpt/HeartCodec-oss"),
        ("bs-roformer", ROOT / "models/music/separator"),
    ]


def asset_files() -> list[tuple[str, Path]]:
    collected: dict[str, Path] = {}
    missing_roots: list[str] = []
    for category, directory in candidate_roots():
        if not directory.is_dir():
            missing_roots.append(f"{category}: {directory}")
            continue
        found = 0
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in MODEL_SUFFIXES:
                continue
            if any(part in {".cache", ".git", "__pycache__"} for part in path.relative_to(directory).parts):
                continue
            if path.stat().st_size < MIN_ASSET_BYTES:
                continue
            relative = path.relative_to(ROOT).as_posix()
            collected[relative] = path
            found += 1
        if found == 0:
            missing_roots.append(f"{category}: no model/config assets found under {directory}")
    if missing_roots:
        raise RuntimeError("Missing required model asset roots/files:\n- " + "\n- ".join(missing_roots))
    return [(name, collected[name]) for name in sorted(collected)]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build() -> int:
    files = asset_files()
    records = []
    for relative, path in files:
        records.append({"path": relative, "size_bytes": path.stat().st_size, "sha256": sha256_file(path)})
        print(f"HASH {relative}")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "asset_count": len(records),
        "files": records,
        "note": "Generated after official checkpoint installation. Do not edit this manifest manually.",
    }
    MANIFEST.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(records)} model asset hashes to {MANIFEST.relative_to(ROOT)}")
    return 0


def verify() -> int:
    if not MANIFEST.is_file():
        print(f"FAIL missing model asset hash manifest: {MANIFEST.relative_to(ROOT)}")
        return 1
    try:
        payload: dict[str, Any] = json.loads(MANIFEST.read_text(encoding="utf-8"))
        expected = {str(item["path"]): item for item in payload.get("files", [])}
        actual = {name: path for name, path in asset_files()}
    except Exception as exc:
        print(f"FAIL could not read/collect model assets: {exc}")
        return 1
    failed = False
    for extra in sorted(set(actual) - set(expected)):
        print(f"FAIL unpinned model asset: {extra}")
        failed = True
    for missing in sorted(set(expected) - set(actual)):
        print(f"FAIL missing pinned model asset: {missing}")
        failed = True
    for relative in sorted(set(actual) & set(expected)):
        path = actual[relative]
        item = expected[relative]
        size_ok = path.stat().st_size == int(item.get("size_bytes", -1))
        digest_ok = sha256_file(path) == str(item.get("sha256", ""))
        ok = size_ok and digest_ok
        print(f"{'OK' if ok else 'FAIL'} model SHA-256: {relative}")
        failed |= not ok
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        return build() if args.build else verify()
    except Exception as exc:
        print(f"FAIL model asset integrity: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
