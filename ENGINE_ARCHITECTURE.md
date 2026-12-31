# Naghm Studio engine architecture

## Execution boundary

The public web application never calls a hosted music-inference provider. Express authenticates the Firebase identity, enforces account ownership and daily quota, and calls the FastAPI worker with a private bearer token. The worker accepts only local/private ACE-Step URLs, then uses local Python/model runtimes. Do not expose worker/API ports to the public internet.

## Active generation and editing

| Engine | Runtime | Active functions | Validated boundary |
|---|---|---|---|
| ACE-Step 1.5 | Python 3.11, local REST API | text-to-music; cover; repaint | Upstream documents 10–600 s. The default XL-SFT model does not advertise Complete. |
| HeartMuLa OSS 3B | Python 3.10, CUDA PyTorch, CLI | multilingual full-song generation | This integration caps requests at 240 s until a longer local acceptance test passes. |

ACE-Step's edit interface uses the official REST `/release_task` parameters `task_type`, `src_audio_path`, `instruction`, `repainting_start`, `repainting_end`, and `audio_cover_strength`. `src_audio_path` must be an absolute file path readable by the ACE-Step process. For that reason, the worker stores uploaded source audio beneath `data/edit_inputs/<job-uuid>/`, verifies it using FFprobe, and removes the directory at job completion.

The edit screen currently exposes cover and repaint. Complete is disabled unless an XL-Base checkpoint is installed and selected. It does not implement artist voice cloning or claim that user-selected gender labels synthesize a guaranteed vocal identity. Users must have the legal right to edit the source audio.


## Core-engine training boundary

Only ACE-Step includes an integrated official Training V2 workflow in this release: rights-aware ZIP import, official Training V2 `dataset.json` plus caption/lyrics files, official tensor preprocessing, PEFT LoRA training, artifact verification and a SHA-256 run manifest. The training workflow is operator-only and serialized with inference GPU use. HeartMuLa and BS-RoFormer remain inference-only. Verified ACE-Step LoRA adapters are listed by training run ID and dataset name. Before a generation request, the worker resolves the ID to its private `final/` directory, verifies both PEFT files and base-model compatibility, calls the local ACE-Step REST `/v1/lora/load` endpoint, enables the adapter, and verifies `/v1/lora/status` before submitting `/release_task`. The REST loader accepts the adapter directory containing `adapter_config.json` and `adapter_model.safetensors`; the weight file path is retained for integrity checks and SHA-256 audit. Adapter switching or returning to the base model restarts only the project-managed ACE-Step process to clear in-memory adapter state. If the required REST LoRA endpoints are unavailable, the UI disables trained-adapter selection and the worker fails closed rather than claiming the weights were applied.

## Stem separation profiles

| UI profile | Runtime/model | Expected outputs |
|---|---|---|
| `two_stem` | `audio-separator` + BS-RoFormer `model_bs_roformer_ep_317_sdr_12.9755.ckpt` | vocals, instrumental |

This release intentionally exposes only the core BS-RoFormer separator. A separator job is not marked successful merely because the command exits zero. Both output files must exist, exceed the minimum size, decode with FFprobe, and match the expected two-stem output count. The engine does not promise isolated instrument stems.

## Reproducibility and weights

The installer writes `engines/engine-lock.json` with exact source commit IDs, HeartMuLa Hub revision pins and the BS-RoFormer checkpoint SHA-256. It also captures available ACE-Step Hub cache refs in `engines/huggingface-cache-lock.json`. After all required checkpoints are installed, `scripts/hash-model-assets.py --build` creates `models/music/checkpoint-sha256.json`, recording the size and SHA-256 of each discovered model/config asset across the three engines. Startup runs `scripts/verify-engine-lock.py`, which verifies source revisions, Hub revisions, dependency-lock hashes, required checkpoint/config files, and every model asset against that local manifest; missing, changed or unexpected assets block startup. Subsequent installs reuse recorded pins by default. Explicitly update only after reviewing upstream changes with `NAGHM_UPDATE_ENGINES=1` or a selected `NAGHM_*_REF`. `engines/worker-python-freeze.lock.txt` records the worker Python dependency environment after installation. Upstream model checkpoints and the generated SHA manifest remain outside the source archive and are stored under `models/` or the configured Hugging Face cache.

## Deliberately not installed by default

- YuE2 weights referenced in the earlier project notes carry CC BY-NC 4.0; do not use them for a commercial service without separate commercial permission.
- MuLaCover's released weights and output terms are non-commercial absent separate written commercial permission.
- DiffRhythm has not been wired into the production worker adapter in this build. Do not display it as an active engine until a local adapter, supported language scope, model download and real acceptance test exist.

See `../engines/catalog.json` for the machine-readable engine list and individual notes.
