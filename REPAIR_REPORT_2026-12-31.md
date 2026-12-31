# Naghm Studio — Source Repair Report

Date: 2026-12-31  
Source: uploaded `NaghmStudio_Repaired_2026-12-31(1).zip`  
Scope: correct the actual uploaded source tree while preserving its product identity and existing application components. z.ai remains hosting infrastructure only. The active music engines remain ACE-Step 1.5, HeartMuLa OSS 3B + HeartCodec, and BS-RoFormer two-stem.

## Changes made

1. Pinned the web Firebase SDK to `firebase@12.19.0`. The prior `firebase@13.5.1` dependency tree brought a transitive Node-24-only package, conflicting with the project's Node 22 engine range and `engine-strict=true`.
2. Removed the stale `package-lock.json` describing Firebase 13.5.1. A lockfile generated from the corrected manifest must be created and verified on a network-enabled deployment host; the installer now creates it with strict engine checks and immediately validates it with a clean `npm ci`.
3. Completed localization of the remaining visible task-mode descriptions, language selector, separator panel, private audio library, training readiness labels, and training run statuses. English and Arabic dictionaries contain **141 matching keys each**. Model names, engine identifiers, dialect and maqam values remain Latin-script technical/data identifiers where those exact values are sent to the engines.
4. Added `scripts/prepare-release.sh` to remove only ephemeral SQLite runtime state, pytest fixtures, Python bytecode, and cache directories. The worker recreates its SQLite database and schema on startup. Test sources, fixtures/templates, migrations, documentation, and preserved UI assets remain included.
5. Preserved the existing responsive layout breakpoints, logo, emblem, colors, and active engine architecture. No mock engines, model weights, or generated test audio were added.
6. Updated README and deployment notes to explain the strict dependency installation sequence and the source-archive limitations.

## Verification performed in this workspace

| Check | Result |
|---|---|
| ZIP extraction / archive integrity | Passed |
| Python worker suite | **34 passed** |
| Python syntax compilation | Passed |
| Bash syntax | Passed for all 9 shell scripts |
| JSON syntax | Passed for all 7 JSON files |
| TypeScript/TSX parser | Passed for 11 source files (syntax parse only; not a typecheck) |
| English/Arabic dictionary parity | Passed: 141 keys per language, identical key sets |
| Release cleanup | Passed: no runtime SQLite DB, pytest fixtures, or Python caches remain outside preserved UI assets |
| Obvious local-secret scan | Passed: no `.env`, service-account JSON, or private-key-named files found; templates remain |
| `npm install` / regenerated lock | Not completed: `registry.npmjs.org` DNS was unavailable in this workspace |
| `npm ci --engine-strict` | Pending a newly generated lock on a network-enabled target host |
| TypeScript semantic typecheck / Vite production build | Not verified: dependencies are not installed in this workspace |
| GPU inference / real song generation / BS-RoFormer inference / LoRA | Pending GPU host, genuine checkpoints, and rights-cleared training audio |

## Required target-host verification

Use the project's declared Node.js `>=22.12.0 <23` and npm `>=10.8.0`, Python 3.11 for the worker/ACE-Step environment, and the documented NVIDIA GPU and storage gates. On a network-enabled host, run:

```bash
npm install --no-audit --no-fund --engine-strict
npm ci --no-audit --no-fund --engine-strict
npm run build
python3.11 -m pytest -q services/music-worker/tests
bash scripts/check-deployment-host.sh
bash scripts/zai-install-core.sh
```

The installer runs the preflight, strict npm lock generation/validation when the lock is absent, production build, engine installation, lock verification, and database migration. After installation, run the local readiness and genuine GPU acceptance scripts. Retain the generated `package-lock.json` in the deployed source tree after it passes review.

## Honest completion boundary

This source repair does **not** claim that the current workspace completed `npm ci`, a semantic TypeScript typecheck, a Vite production build, genuine model inference, real song generation, BS-RoFormer separation, or LoRA training. Those remain pending until the exact deployment host has the network, dependency tree, checkpoints, and GPU resources needed to run them.
