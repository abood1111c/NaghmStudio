# Naghm Studio — Source Audit and Remaining Production Acceptance

**Audit date:** 2026-12-31  
**Scope:** Active root application, API server, TypeScript/React frontend, Vite configuration, Python music worker, deployment scripts, source packaging, localization, and API middleware security.

## Executive result

The source tree has been corrected and source-level verification has passed. This environment cannot complete the full production acceptance because npm registry DNS is unavailable, the required web dependencies and root npm lockfile are absent, and this host does not provide the required Python interpreters, PostgreSQL client, NVIDIA GPU, or persistent disk capacity.

This is a source-correction and source-test result, **not a 100% production deployment certification**. No model weights, generated songs, separation outputs, or LoRA-training results have been fabricated.

## Corrections included

- Kept the existing product identity, Arabic/English interface, original emblem and colors, and the approved three-engine catalog: ACE-Step 1.5, HeartMuLa OSS 3B + HeartCodec, and BS-RoFormer.
- Kept z.ai as hosting infrastructure only; inference URLs are required to resolve to loopback services.
- Aligned the TypeScript `@/*` path alias with Vite's `@` alias and configured complete root-project TypeScript inputs.
- Corrected the Vite project-root resolution for ESM and kept the build's asset-copy behavior.
- Added explicit `typecheck`, build, localization, API-security, worker-test, and source-verification scripts.
- Pinned the Firebase Web SDK to 12.19.0 to avoid the Node-24-only Firebase 13 dependency chain while preserving the application's Firebase App/Auth usage.
- Kept `engine-strict=true` and the Node 22.12+/npm 10.8+ project engine range; dependency installation is not allowed to ignore engine failures.
- Added a localization AST check. The English and Arabic dictionaries each contain 141 matching keys, and 131 UI translation references resolve.
- Added an AST-based API route security audit. It inspects 27 API route declarations, requires authentication on private routes before handlers and multipart upload middleware, and verifies that the public audio proxy validates its signed user-bound token.
- Moved verified training-operator authorization before the training ZIP upload middleware so an unauthorized request cannot first consume the multi-gigabyte upload allowance.
- Added best-effort deletion of an upstream worker job if the API cannot link its accepted job ID to the account's database row. This cleanup is not guaranteed if the worker has already started the job.
- Improved frontend handling of dashboard/engine refresh failures, song-poll errors, logout errors, and browser audio-playback rejection.
- Removed the duplicate dataset SQL lookup in the worker.
- Added release cleanup for temporary test databases, pytest caches, and generated Python bytecode without deleting source, migrations, documentation, tests, fixtures, or branding assets.

## Checks passed in this environment

| Check | Result |
|---|---|
| Shell script syntax | Passed for project shell scripts |
| Project JSON files | Passed: package.json, tsconfig.json, metadata.json, engines/catalog.json |
| Python source compilation | Passed using the available Python 3.13.5 |
| Worker test suite | **34 passed** |
| Localization parity | **141 English / 141 Arabic keys**, identical; 131 UI translation references resolved |
| API route security audit | **27 API routes inspected**; authentication precedes private handlers and multipart uploads; training-admin check precedes training ZIP upload |
| TypeScript/TSX syntax parsing | **13 files, 0 syntax diagnostics** |
| Direct dependency/import audit | No missing direct packages for active TypeScript imports |
| Release ZIP integrity | Verified after archive creation |

The worker tests were executed under the available Python 3.13.5 environment. Production scripts still require Python 3.11 for the worker/ACE-Step environment and Python 3.10 for HeartMuLa.

## Not completed — environment blockers

### npm, TypeScript and Vite

- The source archive intentionally contains no generated root `package-lock.json`; the only preserved frontend lockfile belongs to a separate archived UI project and must not be copied into the active root application.
- `npm ping` failed resolving `registry.npmjs.org` with `EAI_AGAIN`. An attempt to generate the root lockfile could not complete and did not produce a lockfile.
- `npm ci` cannot run without a valid root lockfile and installed dependencies.
- The active project pins TypeScript 7.1.2, but only a global TypeScript 5.8.3 is available. The project dependencies and Node/Vite type packages are not installed.
- A direct typecheck reports missing `@types/node` and `vite/client` declarations. This does not establish whether there are or are not further semantic TypeScript errors once all dependencies are installed.
- The complete TypeScript semantic check and Vite production build therefore remain **NOT VERIFIED**.

### Host and model acceptance

The deployment preflight reported **13 PASS / 5 FAIL**. Missing requirements:

1. Python 3.10.
2. Python 3.11.
3. PostgreSQL client (`psql`).
4. NVIDIA driver/GPU visible through `nvidia-smi`.
5. At least 150 GiB free persistent storage (approximately 30 GiB is available here).

Real ACE-Step generation, HeartMuLa generation, BS-RoFormer GPU separation, LoRA training, and WAV/MP3 end-to-end validation remain **PENDING** on the target GPU server.

## Exact completion sequence on the networked deployment host

Use Node.js 22.12+ and npm 10.8+ with `engine-strict=true`, and restore DNS/network access to `registry.npmjs.org`:

```bash
npm install --package-lock-only --ignore-scripts --no-audit --no-fund --engine-strict
test -s package-lock.json
npm ci --no-audit --no-fund --engine-strict
npm run typecheck
npm run check:localization
npm run check:security
npm run test:worker
npm run build
```

Retain the generated root `package-lock.json` as part of the release and rerun `npm ci` from a clean checkout to prove reproducibility.

For the full GPU deployment, configure `.env` with real secrets and Firebase/PostgreSQL credentials, then run:

```bash
bash scripts/zai-install-core.sh
bash scripts/start-local-services.sh
bash scripts/check-local-readiness.sh
bash scripts/acceptance-generate.sh
```

The installer requires the project's declared NVIDIA/VRAM and storage gates and installs only the three approved local engines. Run actual ACE-Step and HeartMuLa inference tests, an actual BS-RoFormer two-stem test, validate resulting audio with FFprobe and human listening, and retain logs and model hashes as acceptance evidence.

## LoRA clarification

LoRA training is **not required** to generate music from the approved pretrained checkpoints. It is an optional adaptation stage for customizing a model using a rights-cleared dataset. This release's documented training path is for ACE-Step; HeartMuLa and BS-RoFormer are inference-only in this project. Do not mark LoRA as trained until a real GPU training run and output checkpoint have been validated.

## Final status

**Source-level verification: PASS.**  
**npm clean install / root lockfile: BLOCKED by registry network.**  
**Full TypeScript semantic check / Vite production build: NOT VERIFIED.**  
**Real GPU inference / separation / LoRA: PENDING target hardware.**

Do not label this source package as 100% production accepted until every remaining installation, build, GPU inference, database migration, and audio acceptance step has passed on the actual deployment host.
