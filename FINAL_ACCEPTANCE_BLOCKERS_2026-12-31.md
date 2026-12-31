# Naghm Studio — Final Acceptance Evidence and Blocking Conditions

Date: 2026-12-31
Source: `NaghmStudio_Corrected_Source_2026-12-31.zip`

## Scope

This report records only checks actually executed in the available container. It does not claim production acceptance where required infrastructure or package downloads were unavailable.

## Verified in this environment

- Source archive extracted successfully.
- Node.js `v22.16.0` and npm `10.9.2` are available.
- Shell syntax check: `bash -n scripts/*.sh` passed.
- Python syntax compilation passed for `scripts/*.py` and `services/music-worker/app/main.py`.
- Worker tests: `python3 -m pytest -q services/music-worker/tests` — **34 passed**.
- `scripts/check-deployment-host.sh`: 13 PASS, 5 FAIL.

## Blocking results

### npm dependency installation and lockfile

- `package-lock.json` is not present at the project root.
- `npm view firebase@12.19.0` failed with `EAI_AGAIN` while resolving `registry.npmjs.org`.
- `npm install --package-lock-only --ignore-scripts --offline --no-audit --no-fund` failed with `ENOTCACHED` because the npm cache does not contain required registry metadata.
- Therefore `npm ci` cannot be executed: it requires a valid lockfile and installed package tarballs. No fabricated or incomplete lockfile was created.

### TypeScript and Vite

- The globally available TypeScript is `5.8.3`, while the project pins TypeScript `7.1.2`.
- Running global `tsc --noEmit` fails because the project's dependencies/types are not installed (`@types/node` and `vite/client` are missing).
- Vite is not installed in this environment. A production Vite build cannot be honestly reported as passed.

### Host and GPU acceptance

The deployment host check reported:

- Python 3.10: missing.
- Python 3.11: missing.
- `psql`: missing.
- NVIDIA driver/GPU: not visible (`nvidia-smi` missing).
- Free disk: approximately 30 GiB, below the project's 150 GiB deployment gate.

PyTorch in the available Python environment is CPU-only (`2.10.0+cpu`); `torch.cuda.is_available()` is false and device count is zero.

Consequently, these tests were not run and remain **PENDING**:

- Real ACE-Step music inference.
- Real HeartMuLa inference.
- Real BS-RoFormer vocal/instrumental separation using the pinned checkpoint.
- Actual ACE-Step LoRA training on a rights-cleared corpus.
- End-to-end WAV/MP3 generation/export acceptance.

The archive contains no model checkpoints in `models/`; the installer is designed to obtain them on the target host.

## Required completion on the target z.ai GPU host

1. Provide Linux x86_64 with the project's required Python 3.10/3.11 environments, PostgreSQL client/server access, NVIDIA driver/CUDA-compatible GPU, and at least 150 GiB free persistent disk.
2. Restore DNS/network access to `registry.npmjs.org` and required model repositories.
3. Run `npm install --no-audit --no-fund --engine-strict` once to generate the real root `package-lock.json` from the declared dependencies; review and commit that lockfile.
4. Run `npm ci --no-audit --no-fund --engine-strict` from a clean checkout.
5. Run `npm run build` and preserve its logs and `dist/` artifact as evidence.
6. Run the deployment installer and engine lock verification.
7. Run genuine inference, separation, and LoRA training acceptance tests and retain output hashes, logs, and audio samples.

## Release status

**Source-level checks: partially verified. Full production acceptance: NOT YET ESTABLISHED.**

No mock inference, fabricated model weights, synthetic lockfile, or simulated GPU result was used.
