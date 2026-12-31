# Naghm Studio — Local AI Music Production

Naghm Studio is a self-hosted music-production web application. The web UI and API run on your server; music inference is performed by local model processes, not by Gemini, browser WebLLM, or a hosted music-generation API.

> **Deployment status:** This source rebuild is implemented, but the uploaded archives did not contain trained Naghm weights, song-training audio, or pretrained music checkpoints. The install script downloads the selected upstream model weights onto your server. Do not enable production generation until `/api/v1/engines` reports the required engines as ready and an actual song-generation acceptance test passes.

## Official engine sources

- ACE-Step 1.5: https://github.com/ACE-Music/ACE-Step-1.5
- HeartMuLa / HeartLib: https://github.com/HeartMuLa/heartlib
- Neural separation runtime: https://github.com/nomadkaraoke/python-audio-separator

The code and weights are fetched from the official publishers during server setup and run locally. This project does not include upstream repositories or checkpoints in its source ZIP. ACE-Step's official model card labels the XL-SFT weights MIT and describes commercial use, but the upstream issue requesting further clarification of weight/output scope remained open at audit time; obtain a written rights-holder clarification before offering paid generation. Review each repository and individual model-card license before commercial deployment. YuE2 is not installed because the referenced weights are non-commercial (CC BY-NC 4.0) without a separate commercial license.

## Included

- Modern responsive studio, song library, private audio upload/download, neural stem-separation page, and engine diagnostics.
- English-first interface with automatic Arabic/RTL mode when the browser's preferred language is Arabic. Other browser languages currently use English/LTR. No IP geolocation is collected.
- Local FastAPI music worker protected by an internal bearer secret.
- PostgreSQL user/song storage, Firebase Authentication, private per-user files, and a database-atomic limit of **5 songs per user per Riyadh calendar day**. The allowance changes at 00:00 in `Asia/Riyadh`; failed generations are refunded when their status is polled.
- ACE-Step 1.5 adapter for long-form generation (upstream documents 10–600 seconds), plus source-audio `cover` and time-range `repaint` tasks. `complete` is disabled under the default XL-SFT checkpoint; the upstream model matrix assigns it to XL-Base.
- HeartMuLa OSS 3B adapter for multilingual generation, capped here at 240 seconds until longer output is specifically validated.
- `audio-separator` with the pinned BS-RoFormer checkpoint for neural **two-stem** separation (vocals and accompaniment). This release exposes no optional non-core separator engine or multi-stem profile.
- A local engine catalog and immutable Git commit lock are written under `engines/`; the installer reuses recorded commits unless explicitly told to update.

## Prerequisites

Linux server recommended. Install:

- Node.js 22.12.x and npm 10.8+ (Node 23 is outside the declared engine range). Firebase is pinned to 12.19.0 to avoid the Node-24-only dependency chain used by Firebase 13.x.
- Python 3.11 for the ACE-Step service and worker; Python 3.10 for HeartMuLa.
- `uv`, Git, FFmpeg/FFprobe, `curl`, and the Hugging Face CLI (`hf`). The install script installs `hf` using `uv tool` when missing.
- PostgreSQL 15 or newer.
- NVIDIA driver, `nvidia-smi`, and CUDA-enabled PyTorch/ONNX Runtime in each dedicated engine environment. The installer and startup script verify CUDA separately inside ACE-Step, HeartMuLa and the BS-RoFormer worker.
- Naghm deployment policy: at least 16 GiB visible VRAM for the ACE-Step training gate (20 GiB+ recommended), plus at least 150 GiB free persistent disk before downloading checkpoints and tensor caches. These are project safety gates, not upstream minimum hardware claims; exact model performance still requires an acceptance run on the target GPU.

Example Ubuntu packages:

```bash
sudo apt update
sudo apt install -y git ffmpeg postgresql postgresql-contrib curl build-essential python3.11 python3.11-venv python3.10 python3.10-venv
```

Install `uv` from its official installer. For CUDA-enabled PyTorch in the HeartMuLa environment, choose the exact wheel for your installed NVIDIA driver and CUDA runtime using the official selector at https://pytorch.org/get-started/locally/; the readiness check intentionally keeps HeartMuLa disabled if that environment only has CPU PyTorch. Then check `node --version`, `python3.10 --version`, `python3.11 --version`, `ffmpeg -version`, `ffprobe -version`, `uv --version`, and `nvidia-smi`.

## Web dependency, TypeScript and Vite verification


The source archive includes the matching `package-lock.json` but does not bundle `node_modules`. On a network-enabled host with Node.js 22.12+ and npm 10.8+, install the exact locked dependencies and run the checks:

```bash
npm ci --no-audit --no-fund --engine-strict
npm run typecheck
npm run check:localization
npm run check:security
npm run build
```

The `build` script runs the complete TypeScript project check before Vite production bundling. `npm run test:worker` runs the Python worker suite with Python 3.11; `npm run check:source` validates shell/Python/JSON/localization and runs the worker tests with an available Python 3 interpreter; `npm run verify` runs TypeScript, localization, API security-route checks, and worker tests. `npm run check:security` independently audits authentication coverage and confirms that training-archive operator authorization runs before Multer writes the upload to disk. Install test-only Python packages with `python3.11 -m pip install -r services/music-worker/requirements-dev.txt`.

The root Vite configuration uses ESM-safe project-root resolution and the `@/*` alias resolves to `src/*`, matching `tsconfig.json`. `src/vite-env.d.ts` provides Vite client types. Do not mark TypeScript or Vite as passed until the commands above complete successfully on the target host.

## Install and configure

For the z.ai-hosted deployment, the recommended single orchestration command is `bash scripts/zai-install-core.sh`. It performs the host preflight, checks that inference URLs are loopback-only and that only the three declared core engines are active, validates required secrets, installs the web dependencies, builds the frontend, installs/pins the three core engines, verifies the engine lock and applies database migrations. It does not call a z.ai model API or install a z.ai-specific engine. It intentionally stops at installation; start the local services in a separate terminal with `bash scripts/start-local-services.sh`, then run `bash scripts/check-local-readiness.sh` and `bash scripts/acceptance-generate.sh`.

For a manual web build on a network-enabled host, run `npm ci --no-audit --no-fund --engine-strict` using the included lockfile, then run `npm run build`. The lockfile root dependencies, devDependencies and Node/npm engine constraints match `package.json`; `npm install --package-lock-only --offline` reports the lock is up to date. The z.ai installer uses the included lockfile for a clean install before building.

The manual sequence below describes each stage and is useful for troubleshooting.

1. Create a PostgreSQL database and role for this application. Do not expose PostgreSQL to the public internet.
2. Copy `.env.example` to `.env`. Set the SQL credentials, Firebase project and service-account credentials, `NAGHM_INTERNAL_TOKEN`, and `STREAM_SIGNING_SECRET`. The template sets both `ACESTEP_MODEL` and `ACESTEP_CONFIG_PATH` to `acestep-v15-xl-sft`; keep them identical. To enable the optional `complete` edit task, change both to `acestep-v15-xl-base` before installing the checkpoints. Hardware requirements vary with the selected ACE-Step checkpoint, precision, offload mode, language-model settings, duration and concurrency. The project enforces a conservative minimum of 16 GiB visible VRAM for ACE-Step training and recommends 20 GiB or more; this is not a guarantee that every training configuration fits. For inference, use the upstream model-specific guidance and require a successful local acceptance test on the exact z.ai instance before enabling public generation. Use two different random secrets (at least 32 characters each); do not commit `.env`.
3. Configure Firebase Authentication and enable Google sign-in in your own Firebase project. Set the matching `VITE_FIREBASE_*` web configuration and server-side `FIREBASE_PROJECT_ID`, `FIREBASE_CLIENT_EMAIL`, and `FIREBASE_PRIVATE_KEY`. Alternatively, configure Application Default Credentials for the server process.
4. Apply the database migration:

   ```bash
   npm run db:migrate
   ```

5. Install local engine sources, dependencies and published weights:

   ```bash
   bash scripts/install-engines-linux.sh
   ```

   This first checks for a CUDA-visible NVIDIA GPU, at least 16 GiB visible VRAM and 150 GiB free persistent disk. It checks out the official ACE-Step and HeartMuLa source repositories, creates separate Python environments, then verifies CUDA inside the ACE-Step and HeartMuLa environments before downloading checkpoints. It downloads ACE-Step shared assets, the selected DiT and LM, plus pinned HeartMuLa checkpoints. It then verifies the ACE-Step shared VAE config/weights, Qwen3 text-encoder config/weights, tokenizer and selected checkpoint assets before reporting training preprocessing as available. It runs a short real HeartMuLa song-generation smoke test and validates the audio with FFprobe. It then installs `audio-separator[gpu]`, requires the ONNX Runtime CUDA execution provider (no silent CPU fallback), verifies the pinned BS-RoFormer checkpoint hash and runs a two-stem inference smoke test. CUDA is checked separately in ACE-Step, HeartMuLa and separator-worker Python environments. Synthetic fixtures validate runtime wiring only; they do not measure music quality or separation quality on real songs. Git source commits, HeartMuLa model revisions and the separator checkpoint hash are recorded in the engine lock files; Hugging Face cache revisions for ACE-Step are captured when the official downloader creates cache refs. After installation, a model-asset SHA-256 manifest is generated for every discovered checkpoint/config file and verified on subsequent startup. Runtime services start in Hugging Face offline mode so they do not silently move to a newer checkpoint. All repositories and weights are stored under `engines/` and `models/`, which are intentionally excluded from the source ZIP. The source ZIP does not carry model weights; it downloads the pinned official checkpoints onto the persistent z.ai server during installation.

6. Install web dependencies and build. The source archive includes a `package-lock.json` whose root dependency, devDependency and engine maps match `package.json`. Run the clean install and production build on the deployment host:

   ```bash
   npm ci --no-audit --no-fund --engine-strict
   npm run build
   ```

7. Start local inference services and the web app. The launcher rechecks all three CUDA environments, all model checkpoints and immutable hashes; it waits up to nine minutes for the exact configured ACE-Step model to be reported ready before it starts the public web API:

   ```bash
   bash scripts/start-local-services.sh
   ```

   ACE-Step listens on `127.0.0.1:8001`, the internal worker on `127.0.0.1:8100`, and the web API on the configured `PORT` (default `3000`). Only expose the web API through a TLS reverse proxy. Do not expose the worker, model APIs or database ports publicly.

8. In a second shell, verify engine readiness:

   ```bash
   bash scripts/check-local-readiness.sh
   ```

   A model is not ready merely because its repository directory exists: the installer creates `models/music/checkpoint-sha256.json`, and startup verifies the digest and size of every discovered core checkpoint/config file, checks CUDA inside each dedicated runtime, verifies the HeartMuLa generation assets and BS-RoFormer CUDAExecutionProvider, and waits for the selected ACE-Step model to report ready. The readiness gate requires all three core engines (ACE-Step, HeartMuLa and BS-RoFormer); a missing or changed engine blocks production startup and generation requests fail without consuming quota.

## Generation behavior and limits

- The UI offers 30 seconds to 10 minutes. The backend accepts 10–600 seconds. ACE-Step's current API documents this duration range and includes Arabic (`ar`) among its supported vocal-language codes; this is language-level model support, not a guarantee of a particular Gulf dialect, singer identity, or perfect pronunciation.
- Requests over 240 seconds are routed only to ACE-Step. If its configured model is not ready, they fail without using quota.
- Requests up to 240 seconds use ACE-Step when ready, otherwise HeartMuLa when ready. Arabic `ar` is passed to ACE-Step's vocal-language parameter. Arabic/Khaliji style tags are still prompts, not dialect-specific training or measured pronunciation quality. HeartMuLa's current repository describes multilingual generation across almost all languages, but that broad statement alone does not establish Saudi/Gulf pronunciation quality.
- Vocal generation requires user-supplied lyrics. A chosen male/female lead is a conditioning request, not a guarantee of a particular voice identity or performance quality.
- The private audio upload page is a per-user file library. A separate Remix/Edit page now sends uploaded source audio to ACE-Step's official `cover` and `repaint` task types. `complete` is disabled until the XL-Base checkpoint is installed and selected. The source is stored in a per-job worker directory and removed when the job finishes. Each edit consumes one of the five daily song-generation allowances.
- There is no artist voice-cloning feature or custom-singer training screen in this build. Cloning or imitating a real artist requires a separate, legally reviewed, consent-based model and workflow; a name or an uploaded recording alone is not authorization.
- A successful song is only published after FFprobe confirms the output file and that it reaches at least 70% of the requested duration (with an 8-second minimum). Listen-test the result on the deployment server before approving it for production use.
- Five generations per signed-in account per `Asia/Riyadh` date are permitted. The PostgreSQL upsert reserves quota atomically so concurrent requests cannot exceed the cap.

## Source audio editing and privacy

The Remix/Edit feature integrates ACE-Step 1.5's documented `cover` and `repaint` task types. The `complete` task is blocked by the worker unless an XL-Base checkpoint is configured, because the default XL-SFT model does not advertise it. The source audio is uploaded to the authenticated API, forwarded only to the local worker, written into a UUID-scoped temporary directory, checked by FFprobe, and passed as a server-local `src_audio_path` to the local ACE-Step API. The worker removes the temporary source directory after the task succeeds or fails. Repaint time ranges are validated, and cover strength is constrained to the model API's 0–1 range. This is model-powered audio editing, not a non-neural EQ/filters fallback.

Engine readiness now has a sanitized public endpoint for the UI; detailed readiness and storage diagnostics require authentication because they contain server-side paths and runtime details. Worker endpoints remain protected by `NAGHM_INTERNAL_TOKEN`. Deleting a completed song also requests deletion of its worker-side output file.

See `engines/catalog.json` for the active engine catalog, official upstream links, task scope and deliberate exclusions. See `docs/ENGINE_ARCHITECTURE.md` for the system boundaries.

## ACE-Step training and Arabic / Gulf dialect adaptation

The project includes an **operator-only training workflow** for the existing ACE-Step core engine. This is not a z.ai service and does not add a custom Naghm model. Operators explicitly listed in `NAGHM_TRAINING_ADMIN_EMAILS` can import a rights-cleared ZIP from the Training page, run the official ACE-Step Training V2 preprocessing command, then run the official PEFT LoRA trainer. The workflow is real model training, not a procedural audio effect or placeholder: it creates model-specific tensor files and, after successful training, verifies the final `adapter_config.json` and `adapter_model.safetensors` files and records their SHA-256 digests and run manifest.

The import ZIP must contain exactly one `manifest.csv` plus its referenced recordings. Each row must include filename, accurate lyrics/transcript (mandatory when vocals are present), caption, language, actual dialect, voice-presence flag, speaker consent when applicable, rights-holder permission, training permission and a traceable license reference. Optional verified annotations include instruments, rhythm, maqam, BPM, key and time signature. Every file is probed with FFprobe; sample rate, channels, duration and duplicate SHA-256 are checked. The validator writes the upstream-compatible `dataset.json` (`metadata` + `samples`) and matching audio/lyrics/caption sidecars. Captions sent to ACE-Step include the language, actual dialect, instruments, rhythm and maqam; lyrics are passed in the sample record. BPM, key and time signature are retained as metadata, but are not claimed as direct conditioning unless the pinned upstream preprocessor/model consumes them. Import **does not train or create tensors**. The separate Training page preprocessing stage invokes the upstream ACE-Step tensor preprocessor and must create model-specific `.pt` tensors before training can start. Only a dataset whose tensors are successfully generated for the selected base-model variant can enter LoRA training.

Training requires CUDA visible inside the dedicated ACE-Step Python 3.11 environment and at least 16 GiB of visible VRAM; 20 GiB or more is recommended. This is only a gate, not a guarantee that every duration, batch size or rank fits. The project serializes preprocessing/training against generation, editing and separation. In managed mode, it pauses only its own verified ACE-Step process group before GPU training and restarts the service afterward, requiring a successful readiness probe before it is marked ready again.

**Trained adapter inference is integrated into the normal generation path.** The project pins ACE-Step commit `2e59c9d00d62c86ddb3d3b779203a20663f001f7`, which includes the native `/v1/lora/load`, `/v1/lora/scale`, `/v1/lora/toggle`, and `/v1/lora/status` REST routes. After a successful training run, the Studio refreshes the verified adapter catalog and lets the operator choose a training dataset as a generation style. The worker resolves the selected run ID to its private `final/` folder, verifies both PEFT files and the base-model variant, loads the adapter directory into ACE-Step, sets the LoRA scale, enables it, and verifies the exact active adapter before submitting `/release_task`. The browser never sends a filesystem path. Switching adapters or returning to the base model restarts only the ACE-Step process owned by this project's launcher, preventing stale LoRA state from contaminating later generations. This confirms that the weights are actually loaded for inference; it does not, by itself, prove a measurable improvement in musical quality. Evaluate trained styles against held-out songs and native-speaker listening tests before making quality claims. LoRA inference must use a non-quantized ACE-Step model, as required by the upstream loader.

Only ACE-Step has a supported training path in this build. HeartMuLa 3B + HeartCodec and BS-RoFormer are inference-only: the pinned official HeartMuLa release does not provide a verified fine-tuning workflow, and BS-RoFormer is a separation engine rather than a music-generation/dialect engine. Third-party HeartMuLa fine-tuning forks are not integrated because they are not upstream-supported and have not been verified against the exact model, codec and tokenizer revisions. LoKR is disabled; the integrated flow creates verified PEFT LoRA only.

The uploaded personal archive contained application/UI code, but no audio training corpus, weights or pre-trained adapter. Consequently no Gulf-specific adapter was trained from that archive. Arabic prompting support is not proof of Khaleeji accent, maqam, rhythm or articulation quality. Any claim of dialect adaptation requires a licensed, accurately transcribed corpus, held-out tracks, independent native-speaker listening tests and documented rights/consent review. The manifest fields are declarations; the operator must inspect the referenced evidence.

See [Engine and Training Scope](docs/ENGINE_TRAINING_SCOPE.md) and [z.ai-hosted deployment guide](docs/ZAI_HOST_DEPLOYMENT.md).

## Neural stem separation

The core BS-RoFormer two-stem profile is the only separator included in this release. It separates the lead-vocal stem from the instrumental/accompaniment stem. It does not isolate oud, qanun, drums, bass, guitar or piano into individual tracks. Each result must contain both decodable WAV stems and is scoped to the authenticated account in a private per-job directory.

## Latest strict repair pass (2026-12-31)

The latest repair pass fixed a critical separator result-discovery bug: BS-RoFormer commonly names its outputs `source_(Vocals).wav` and `source_(Instrumental).wav`; the previous broad prefix filter could discard both outputs. The worker now excludes only the exact uploaded source file, requires both expected stem labels, validates each result with FFprobe, checks duration consistency against the source, and records SHA-256 before marking the job successful.

Additional repairs: subprocess timeout/cancellation terminates the complete HeartMuLa/BS-RoFormer process group; the separator cannot report ready without its checkpoint and CUDA-enabled PyTorch plus ONNX Runtime CUDA provider; signed audio playback is checked against a still-owned completed song row; audio/stem downloads stream instead of buffering entire files; upload names are generated with allowlisted extensions; missing temporary upload files are handled inside route error boundaries; malformed audio-file delete IDs return 400; and failed stem ownership-row insertion triggers best-effort cleanup of the worker job.

Latest worker test result after the trained-adapter inference additions: **40 passed**. Python compilation, Bash syntax, JSON validation and TypeScript/TSX syntax parsing passed. A full TypeScript typecheck and Vite build remain unverified because npm dependency installation did not complete before the source-check environment timeout. No GPU inference, training run or song-quality test was performed here.

## Logs, storage and shutdown

- Logs: `logs/`.
- Generated audio: `storage/audio/`.
- Neural stems: `storage/stems/`.
- User audio uploads: `storage/uploads/`.
- Model source and weights: `engines/` and `models/`.
- Stop the local model/worker processes with `bash scripts/stop-local-services.sh`.

Back up PostgreSQL and `storage/` with access controls. Model weights can be re-downloaded through the installer; user audio and database backups are your responsibility.

## Preserved source UI


## Exact model asset integrity

The model installer writes `models/music/checkpoint-sha256.json` after all required upstream model assets are installed. The manifest records a SHA-256 digest and byte size for every discovered checkpoint/config file in the three core engine roots. `scripts/verify-engine-lock.py` checks the manifest before the services can start and blocks missing, modified or unpinned extra files. The manifest is generated on the target z.ai host and is intentionally not shipped in the source archive because no model weights are included.


## Release hygiene and dependency compatibility

- The web Firebase SDK is pinned to `firebase@12.19.0`. The Firebase 12.19.0 release resolves `@firebase/ai@2.16.0`, rather than the Node-24-only `@firebase/ai@3.x` pulled by Firebase 13.x. This project imports only `firebase/app` and `firebase/auth`; it does not use Firebase AI inference. See the upstream release notes: https://newreleases.io/project/github/firebase/firebase-js-sdk/release/firebase%4012.19.0.
- The shipped `package-lock.json` is aligned with the corrected `firebase@12.19.0` manifest: root dependency, devDependency and engine maps match `package.json`, and `npm install --package-lock-only --offline --ignore-scripts --no-audit --no-fund --engine-strict` reports `up to date`. A full `npm ci`, semantic TypeScript check and Vite build could not be completed in this source-check environment because dependency installation timed out; complete those steps on the network-enabled z.ai host.
- `scripts/prepare-release.sh` removes only ephemeral worker databases, pytest fixtures, bytecode and cache directories. The worker recreates `services/music-worker/data/jobs.sqlite3` at startup.
- The Arabic UI now localizes the remaining task-mode descriptions, language selector, separation labels, private-library headings and worker readiness/status labels. Engine and model identifiers remain in Latin script because they are technical identifiers.
