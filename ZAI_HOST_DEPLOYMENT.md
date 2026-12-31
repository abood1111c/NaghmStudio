# Deploying Naghm Studio on a z.ai-hosted Linux server

## What z.ai provides — and what it does not

Install this project on the z.ai server as a regular self-hosted web application. The project uses its own local model engines and checkpoints. It does **not** use a z.ai inference API, a z.ai model engine, or a z.ai-managed fine-tuning service. Do not add z.ai API keys or substitute a hosted model endpoint into `.env`.

The server must expose a normal Linux userspace, persistent disk, outbound connectivity during installation/model download, and an NVIDIA CUDA GPU that is visible to processes inside each isolated project environment. Merely having a z.ai server account or disk allocation does not prove CUDA/GPU availability; verify the actual instance before installing multi-gigabyte model weights. This project does not add a z.ai-specific engine: the hosting provider supplies compute/storage only.

## Host prerequisites

- Linux x86_64 with a supported NVIDIA driver and `nvidia-smi`.
- NVIDIA GPU: 16 GiB VRAM minimum gate for ACE-Step training; 20 GiB or more recommended. Generation can have different requirements depending on model, precision, CPU offload, output length and concurrency.
- Node.js 22.12.x (Node 23 is outside the project engine range) and npm 10.8+.
- Python 3.11 for ACE-Step and Python 3.10 for HeartMuLa, managed through `uv`.
- `git`, `curl`, `ffmpeg`, `ffprobe`, `setsid`, `ps`, `awk`, and `sha256sum`.
- Naghm installation policy requires at least 150 GiB free persistent disk before installation begins. This is a conservative project gate for engine repositories, checkpoints, three runtime environments, generated audio, datasets and preprocessing tensors; it is not a vendor-published upstream minimum.
- PostgreSQL 15+ and the `psql` client for migrations/startup verification, Firebase Authentication project settings, a TLS reverse proxy, and a service account with restricted access.

## Install sequence

The preferred one-command setup is `bash scripts/zai-install-core.sh`. It validates `.env`, enforces local-only ACE-Step/worker URLs and exactly the three core engines, runs host/GPU/storage preflight, installs the web dependencies and production build, executes the pinned engine installer, verifies source/model locks and applies database migrations. It stops after installation so the operator can start and test services explicitly.

Manual steps for troubleshooting:

1. Upload/extract the source archive into a persistent application directory owned by a dedicated Linux service user. Do not run the web service as root.
2. Run `bash scripts/check-deployment-host.sh`. Resolve all `FAIL` results before installing checkpoints.
3. Copy `.env.example` to `.env`, generate long random secrets, configure PostgreSQL/Firebase, and set the allowed training-operator email list. Never commit `.env` or service-account JSON.
4. Review `docs/LICENSE_REVIEW.md`, `engines/engine-lock.json`, and the upstream model cards for the precise checkpoint revisions you are about to download.
5. Run `bash scripts/install-engines-linux.sh`. Before downloads, it requires a visible NVIDIA GPU with at least 16 GiB VRAM and 150 GiB free persistent disk. It pins the upstream revisions, creates isolated Python environments, checks CUDA inside ACE-Step, HeartMuLa and the BS-RoFormer worker environments, downloads the real checkpoints, runs a 30-second HeartMuLa generation smoke test, requires the BS-RoFormer ONNX Runtime CUDA execution provider, verifies the pinned separator checkpoint SHA-256 and runs a two-stem smoke test. It then generates `models/music/checkpoint-sha256.json` over the installed model/config assets. These tests validate model loading and runtime wiring, not musical quality.
6. The source archive includes a `package-lock.json` aligned with `package.json`. Run `npm ci --no-audit --no-fund --engine-strict`, then `npm run build`. Do not deploy if either command fails.
7. Run database migrations and configure the reverse proxy to expose only the web application over HTTPS. ACE-Step (`127.0.0.1:8001`) and the worker (`127.0.0.1:8100`) must remain loopback-only.
8. Run `bash scripts/start-local-services.sh`. The launcher verifies all model asset hashes, requires CUDA separately in all three runtime environments, validates the required database tables, and waits for the exact configured ACE-Step model to become ready before opening the web API. Then run `bash scripts/check-local-readiness.sh`; this check fails unless all three core engines report ready.
9. Run `bash scripts/acceptance-generate.sh` as the operator. This creates a short real song through the local ACE-Step engine and checks the resulting file with FFprobe. It uses the internal worker endpoint, not the per-user daily quota.
10. Test an actual licensed song with BS-RoFormer, and perform listening tests with Arabic/Gulf native speakers before public launch.

## Training the core model

Only the ACE-Step engine has an integrated training workflow. Use an operator account listed in `NAGHM_TRAINING_ADMIN_EMAILS` and the Training page. Provide a ZIP with exactly one `manifest.csv` and referenced audio files. The manifest must include all required rights, consent, lyrics/transcript, language/dialect and caption fields. Import validates files and writes the official Training V2 `dataset.json` (`metadata`/`samples`) alongside the staged audio and text files. The text-encoder caption contains language, dialect, instruments, rhythm and maqam; lyrics are passed explicitly. BPM/key/time-signature remain metadata and are not claimed as direct conditioning unless the pinned upstream code consumes them. Preprocessing creates the official model-specific tensors; training runs the upstream Training V2 LoRA command.

Training is not available until the dedicated ACE-Step Python environment can import CUDA and the GPU meets the configured VRAM gate. The worker automatically serializes training with inference work. Managed deployments pause only the ACE-Step process started by this project and restart it after each training/preprocessing phase. Do not manually launch a second ACE-Step server on the same port/GPU while managed training is enabled.

A trained PEFT LoRA is saved and hashed. The pinned native REST API does not expose a documented adapter selector, so this version does not automatically activate that adapter for Naghm generation. See `docs/ENGINE_TRAINING_SCOPE.md` before claiming the application is generating with a newly trained adapter.

## Network and storage policy

- Runtime generation/edit/separation uses localhost/private worker APIs only.
- Model downloads occur only during installation/update and are pinned in engine lock metadata.
- Use a firewall to block public access to ports 8001, 8100 and PostgreSQL.
- Put checkpoints under `models/` on persistent storage. Back up PostgreSQL, user audio and training datasets separately.
- Do not put training data in a public web root. Restrict filesystem permissions on `models/`, `data/training/`, `storage/` and `logs/`.

## Failure conditions

Do not advertise a deployment as production-ready when the GPU is not visible, required checkpoints are missing, the ACE-Step/HeartMuLa process is not ready, the npm build fails, a generated file fails FFprobe, or the licence/consent audit is incomplete. A local code checkout is not the same as an installed model; a downloaded checkpoint is not the same as a trained project adapter; a successful CLI exit is not proof of music quality.

## Installed model integrity

After the official model installer finishes, `models/music/checkpoint-sha256.json` contains the installed model/config asset paths, byte sizes and SHA-256 digests. `scripts/verify-engine-lock.py` checks that manifest before startup. It fails closed if a model/config asset is missing, changed, or added outside the recorded install set. This manifest is created on the target host because the source archive intentionally contains no model weights. Back it up with the model directory and regenerate it only after a reviewed model update.
