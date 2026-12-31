# Naghm Studio — strict engineering and deployment audit

Audit date: 2026-12-31  
Scope: source rebuild, only the three existing core engines, actual local training path, z.ai as hosting provider only.

## Final scope decision

Exactly three model engines are in the active application:

1. **ACE-Step 1.5** — primary generation and supported source-audio editing; the only engine with an integrated training workflow in this release.
2. **HeartMuLa OSS 3B + HeartCodec** — secondary local music-generation route; inference only.
3. **BS-RoFormer through `audio-separator`** — neural two-stem vocal/instrumental separation; inference only.

FFmpeg/FFprobe, PostgreSQL, Firebase, Node, FastAPI, `audio-separator` and ONNX Runtime are infrastructure/runtime tools, not extra music-generation engines. No z.ai engine/API, hosted music service, Gemini, OpenAI, browser WebLLM, Replicate, Demucs, YuE2, MuLaCover or DiffRhythm is active or installed by the production installer. Original UI/source snapshots remain under `ui-preserved/` for reference and are not imported into active runtime routes.

## Work included in this source revision

- Rebuilt the active Express/PostgreSQL/Firebase API and the private FastAPI worker; model inference endpoints are loopback-only and worker endpoints require an internal bearer secret.
- Added ACE-Step text-to-music, Cover and Repaint tasks. The worker validates source-audio paths and edit ranges; Complete is blocked unless XL-Base is configured because the default XL-SFT setup does not advertise it.
- Added HeartMuLa 3B + HeartCodec local CLI integration, with an application duration ceiling of 240 seconds.
- Added the BS-RoFormer two-stem separator only. It returns vocals and accompaniment; it does not promise isolated oud, qanun, drums, bass or other individual instruments.
- Added preflight validation for the ACE-Step shared VAE, Qwen3 text encoder and tokenizer; Training V2 must not proceed when any is absent.
- Added operator-only ACE-Step Training V2: rights/consent-aware ZIP import, manifest and media validation, upstream-compatible `dataset.json` and sidecars, official tensor preprocessing, PEFT LoRA training, adapter artifact validation, run manifests and SHA-256 records. Preprocessing readiness now independently requires the selected DiT checkpoint, XL alias/silence latent, shared VAE config and weights, Qwen3 text-encoder config and weights, and tokenizer files. This is a real upstream training command path; it is not self-training from ordinary user activity.
- Training is serialized against inference/edit/separation. Managed mode pauses and restarts only the ACE-Step process group created by this project; PID, command, working directory and process-group checks prevent signalling unrelated processes.
- Added explicit CUDA checks inside all three isolated Python environments. BS-RoFormer additionally requires ONNX Runtime's `CUDAExecutionProvider`; CPU fallback is not accepted as a production-ready core separator.
- Installer runs a short, real HeartMuLa generation smoke test and a BS-RoFormer two-stem runtime smoke test with FFprobe validation. The separator smoke fixture is synthetic and proves only model/runtime wiring, not separation quality on music.
- Added exact source/revision/dependency locks and a generated `models/music/checkpoint-sha256.json` manifest for checkpoint/config file integrity. Startup checks that manifest and blocks missing, altered or unexpected model/config files. The manifest is generated on the target host after actual weights are downloaded; it is not included in this source-only ZIP.
- Startup validates the required PostgreSQL schema, CUDA in each runtime environment, required checkpoint/config files and hashes; it waits for the exact configured ACE-Step model to report ready before exposing the web API. The readiness check fails unless all three core engines report ready.
- Added an install preflight requiring Linux x86_64, supported Node/npm, Python 3.10 and 3.11, PostgreSQL client, NVIDIA driver/GPU, at least 16 GiB visible VRAM and 150 GiB free persistent disk. The 16 GiB and 150 GiB thresholds are conservative Naghm deployment gates, not universal upstream model requirements.
- Added upload isolation, private temporary file storage, per-job source directories, owner-scoped downloads/deletion, cleanup after failure, file validation and a five-generation daily account limit using `Asia/Riyadh` calendar days.
- Remediated a critical BS-RoFormer output-discovery defect: output files named `source_(Vocals).wav` and `source_(Instrumental).wav` are no longer excluded by a broad `source*` filter. The worker skips only the exact uploaded source path, verifies both required labels, decodes both with FFprobe, checks duration against the source, and hashes the accepted artifacts before publishing.
- Hardened child-process lifecycle: HeartMuLa and BS-RoFormer run in isolated process groups; timeout/cancellation terminates the full process group, not only the parent process. Separator readiness requires the actual checkpoint, CUDA-enabled PyTorch and ONNX Runtime CUDA provider.
- Hardened the Express boundary: signed audio access is revalidated against an owned, completed song row; audio and stem downloads are streamed instead of buffered as whole-file arrays; uploads use generated names and an allowlisted extension; failed stem ownership-row inserts trigger best-effort worker-job cleanup; temporary-file open failures are caught; and audio-file deletion rejects invalid IDs.
- Added English-first responsive UI with browser-locale Arabic/RTL mode, application branding/logo, and preserved source UI snapshots that are not active integrations.

## Training truth and limitations

- **ACE-Step is the only trainable core engine in this application build.** It uses the upstream Training V2 dataset/preprocessing/trainer path with PEFT LoRA.
- HeartMuLa and BS-RoFormer are integrated for inference only. No verified upstream fine-tuning path for the exact pinned releases is integrated here.
- A trained ACE-Step adapter is stored, verified and hashed. The pinned native ACE-Step REST task contract does not publish a documented adapter selector, so this release does not claim that ordinary Naghm generation automatically uses that adapter.
- No ACE-Step model was trained in the current source-check environment. The supplied ZIP archives contained no rights-cleared audio corpus, preprocessed tensors or pre-trained adapter.
- No Gulf-specific accent, articulation, maqam or rhythm accuracy has been measured. Arabic language-code support and dialect/style prompt text do not equal validated Gulf singing. Native-speaker evaluation on held-out licensed material is required.
- No artist voice cloning or identity imitation is enabled. Male/female descriptions are prompt conditioning, not a guaranteed voice identity.
- ACE-Step's 10–600 second upstream duration range is not evidence that every duration fits the available GPU or produces a complete professional arrangement. HeartMuLa is capped at 240 seconds in this integration.
- The uploaded personal library did not contain weights/training recordings; it has not been described as trained or used to create a model adapter.

## Verification performed in this work environment

| Check | Result | Notes |
|---|---|---|
| Worker unit/integration tests | **34 passed** | Includes auth, local-only URL policy, edit validation, training ZIP/manifest, official dataset JSON, shared VAE/Qwen/tokenizer gates, XL alias integrity, tensor/PEFT artifacts, managed process safety, CUDA/readiness gates, model-asset hash integrity, process-group termination, source-prefixed BS-RoFormer stem discovery, FFprobe duration verification and CPU-only separator rejection. |
| Python syntax compilation | Passed | Worker app/tests and Python scripts. |
| Bash syntax | Passed | Installer, orchestration, startup, shutdown, migration and readiness scripts. |
| TypeScript/TSX syntax parser | Passed | 12 active TS/TSX files parsed; this is not type checking. |
| JSON syntax | Passed | `package.json`, `tsconfig.json`, engine catalog and checked metadata. |
| Active engine-scope grep | Passed | Exactly ACE-Step, HeartMuLa and BS-RoFormer in active runtime; old WebLLM references only in preserved UI snapshots. |
| `npm install` / `npm run build` | **Not completed** | `npm run build` was attempted and stopped at `tsc` because `@types/node` and `vite/client` are unavailable without installed dependencies. The npm registry was not reachable in this environment, so no `node_modules`, generated `package-lock.json`, Vite production build or full TypeScript type check could be completed. The global TypeScript transpile parser reported zero syntax diagnostics across 12 active TS/TSX files, which is not a substitute for type checking. |
| Current host preflight | **Blocked: 13 PASS, 0 WARN, 5 FAIL** | Python 3.10 missing; Python 3.11 missing; `psql` missing; NVIDIA driver/GPU (`nvidia-smi`) missing; only 30 GiB free persistent disk versus the project's 150 GiB gate. |
| Real GPU inference/training here | **Not run** | No NVIDIA GPU or installed model weights were available in this environment. |
| Real music quality and dialect acceptance | **Not run** | Requires deployed checkpoints, source recordings and native-speaker listening tests. |

## Required acceptance on the target z.ai host

1. Run `bash scripts/check-deployment-host.sh` and resolve every FAIL. Do not bypass missing GPU, insufficient disk or missing Python/database prerequisites.
2. Configure `.env`, PostgreSQL, Firebase Authentication and a restricted operator list. Keep `.env` and service-account secrets out of source control.
3. Run `bash scripts/install-engines-linux.sh`. Confirm that the HeartMuLa real-generation smoke test and BS-RoFormer CUDA/two-stem smoke test pass, and that `models/music/checkpoint-sha256.json` is created.
4. Run `python3.11 scripts/verify-engine-lock.py`; all repository revisions, model revisions, dependency locks and installed model hashes must pass.
5. Run `bash scripts/start-local-services.sh` and `bash scripts/check-local-readiness.sh`. All three core engines must report ready; the web API must not start before the exact ACE-Step model is ready.
6. Run `bash scripts/acceptance-generate.sh` and inspect/listen to outputs at 60, 240 and 300+ seconds where supported by the selected model and GPU. Verify duration, decode, clipping, silence, vocal intelligibility and arrangement manually.
7. Test Cover/Repaint on licensed source audio and BS-RoFormer on real commercial-cleared mixed music. Verify both stems and inspect artefacts by listening.
8. Import a rights-cleared training dataset, validate its transcript/dialect/caption quality, run tensor preprocessing and ACE-Step LoRA training, then inspect the resulting adapter and run manifest. Do not claim the main generator adopted the adapter until a documented adapter-loading integration is added and verified.
9. Run `npm install`, generate and retain a `package-lock.json`, run `npm run build`, then perform authentication, account isolation, quota-reset, deletion and concurrent-load tests behind HTTPS.
10. Have native Gulf Arabic speakers evaluate held-out recordings before advertising Gulf dialect, pronunciation, maqam or rhythm quality.

A source-code archive is not a deployed model system. Installed weights are not a trained Naghm adapter. A successful smoke test is not a professional music-quality guarantee. Production status must be based on the acceptance evidence above.
