#!/usr/bin/env python3
"""Record the immutable revisions currently cached by Hugging Face Hub."""
from __future__ import annotations

import json
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
hf_home = Path(os.getenv("HF_HOME", str(Path.home() / ".cache" / "huggingface"))).resolve()
hub = hf_home / "hub"
repos: dict[str, dict[str, str]] = {}
for repo_dir in sorted(hub.glob("models--*")):
    refs = repo_dir / "refs"
    if not refs.is_dir():
        continue
    repo_id = repo_dir.name.removeprefix("models--").replace("--", "/")
    for ref_file in sorted(refs.iterdir()):
        if not ref_file.is_file():
            continue
        commit = ref_file.read_text(encoding="utf-8").strip()
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            continue
        snapshot = repo_dir / "snapshots" / commit
        if snapshot.is_dir():
            repos[f"{repo_id}@{ref_file.name}"] = {"commit": commit, "snapshot": str(snapshot.relative_to(hf_home))}
# Also capture commit hashes stored beside local_dir downloads (used by ACE-Step's official downloader).
local_checkpoints = root / "models" / "music" / "acestep" / "checkpoints"
local_downloads: dict[str, dict[str, str]] = {}
if local_checkpoints.is_dir():
    import re
    for metadata in local_checkpoints.rglob("*.metadata"):
        try:
            content = metadata.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        candidates = re.findall(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", content)
        if candidates:
            local_dir = metadata.parents[3]
            try:
                relative_dir = str(local_dir.relative_to(local_checkpoints))
            except ValueError:
                relative_dir = str(local_dir)
            local_downloads[f"{relative_dir}:{metadata.name}"] = {"commit": candidates[0]}

out = root / "engines" / "huggingface-cache-lock.json"
out.write_text(json.dumps({"schema_version": 1, "hf_home": str(hf_home), "repos": repos, "local_downloads": local_downloads}, indent=2) + "\n", encoding="utf-8")
print(f"Recorded {len(repos)} Hub refs and {len(local_downloads)} local model metadata revisions in {out}")
