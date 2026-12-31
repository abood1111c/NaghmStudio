#!/usr/bin/env python3
"""Resolve a Hugging Face model revision to an immutable commit SHA."""
from __future__ import annotations

import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

if len(sys.argv) not in (2, 3):
    raise SystemExit("usage: resolve_hf_revision.py <repo-id> [revision]")
repo_id = sys.argv[1].strip()
revision = sys.argv[2].strip() if len(sys.argv) == 3 else "main"
if not repo_id or not revision:
    raise SystemExit("repo ID and revision must be non-empty")
url = f"https://huggingface.co/api/models/{quote(repo_id, safe='/')}"
if revision != "main":
    url += f"/revision/{quote(revision, safe='')}"
headers = {"User-Agent": "NaghmStudio-EngineInstaller/1.0"}
token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN")
if token:
    headers["Authorization"] = f"Bearer {token}"
try:
    request = Request(url, headers=headers)
    with urlopen(request, timeout=45) as response:
        body = json.loads(response.read().decode("utf-8"))
except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
    raise SystemExit(f"Could not resolve Hugging Face revision for {repo_id}@{revision}: {error}")
sha = str(body.get("sha", ""))
if not re.fullmatch(r"[0-9a-f]{40}", sha):
    raise SystemExit(f"Hugging Face did not return an immutable 40-character SHA for {repo_id}@{revision}")
print(sha)
