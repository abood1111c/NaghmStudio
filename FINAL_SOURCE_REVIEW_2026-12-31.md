# Naghm Studio — Source Corrections and Verification Record

Date: 2026-12-31

## Changes in this correction pass

- Added explicit npm scripts for complete TypeScript checking, localization verification, worker tests, and source verification.
- Rebuilt the Vite configuration around an ESM-safe project root (`fileURLToPath(import.meta.url)`) instead of relying on `__dirname` in an ESM package.
- Aligned the TypeScript `@/*` path mapping with Vite's `@ -> src` alias.
- Added the Vite client environment declaration file.
- Enabled explicit TypeScript interoperability, JSON-module, casing, and module-syntax checks.
- Added an AST-based localization verifier. It confirms that English and Arabic dictionaries have the same keys and that all `t.*` references exist.
- Added a source verification script for shell syntax, JSON configuration, Python compilation, localization, API route security checks, and the worker test suite.
- Added an AST-based API security audit covering 27 API route declarations, signed-token audio streaming, authenticated private endpoints, and the order of training-admin authorization before multipart archive upload.
- Moved training-archive operator authorization into Express middleware before Multer can write a potentially multi-gigabyte request to disk.
- Added best-effort cleanup for worker jobs accepted upstream when the database cannot link the returned job to the user record; cleanup is explicitly non-guaranteed if a worker job is already running.
- Improved UI error handling for dashboard/engine refreshes, song polling, logout, and rejected browser audio playback.
- Removed an accidental duplicate SQLite query in the training-dataset lookup.
- Improved frontend download/delete error reporting so failures are shown in the UI rather than becoming unhandled promise rejections.
- Added a final Express error boundary that returns safe JSON errors for multipart upload limits, malformed JSON, oversized bodies, and unexpected middleware errors.
- Updated README instructions for first-time lockfile generation, clean npm installation, TypeScript, Vite, and test commands.

## Checks run in the available environment

- `python -m pytest -q services/music-worker/tests`: **34 passed**.
- `bash scripts/verify-source.sh`: **passed** (shell syntax, selected JSON files, Python compilation, localization validation, API security-route audit, and 34 worker tests).
- Localization dictionaries: **141 English / 141 Arabic keys**, all matching; **131** UI translation references resolve.
- API security audit: **27 API route declarations inspected**; private routes require authentication, the public audio proxy verifies the signed per-user token, and training ZIP authorization precedes upload processing.
- TypeScript syntax parser: **12 active TypeScript/TSX files**, zero parse diagnostics.
- Source imports audit: all external packages imported by the active TypeScript application are declared in root `dependencies`/`devDependencies`.
- TypeScript/TSX parsing: all active source files parse without syntax diagnostics using the globally available TypeScript parser.
- `bash -n` across project shell scripts: passed.
- Python compilation across worker and project scripts: passed.

## Checks not completed

The root `package-lock.json` is intentionally not synthesized. There is no root lockfile in the supplied source. The active environment cannot resolve `registry.npmjs.org` (`EAI_AGAIN`) and the npm cache has no required package metadata (`ENOTCACHED`). Thus `npm ci` cannot run in this environment.

The installed global TypeScript is 5.8.3, while the project pins 7.1.2. Root project dependencies, Node types, Vite types, and Vite itself are not installed. Therefore a complete project typecheck and production Vite build remain **not verified**. Run the first-install commands in README on the networked target host, retain the generated root `package-lock.json`, and rerun clean `npm ci`, `npm run typecheck`, and `npm run build`.

The current host has no `nvidia-smi`, no visible NVIDIA GPU, CPU-only PyTorch, no Python 3.10/3.11 interpreters, no `psql`, and approximately 30 GiB free disk versus the project's 150 GiB deployment gate. Real ACE-Step generation, HeartMuLa generation, BS-RoFormer CUDA separation, LoRA training, and actual WAV/MP3 end-to-end acceptance remain **pending on the target GPU host**.

## Release status

This correction pass improves and verifies source-level correctness and worker behavior. It does **not** certify 100% production acceptance. Do not claim TypeScript/Vite build success, real model inference, real separation, or training success until those tasks are executed and evidence is retained on the target deployment host.
