# Naghm Studio — Engine and Training Scope

## Product deployment boundary

Naghm Studio is installed on the user's z.ai-hosted Linux server as a conventional self-hosted application. The host supplies compute, storage, network access for installation, and process supervision only. Naghm Studio does not call z.ai model endpoints, z.ai inference engines, or a proprietary z.ai training service. Its active models are the project's own pinned open-source/local engines.

## Active engine matrix

| Engine | Active role | Training in this release | Data/model location |
|---|---|---|---|
| ACE-Step 1.5 XL / supported variants | Primary music generation and source-audio editing | **Yes — official Training V2 LoRA workflow** | `engines/ACE-Step-1.5`, `models/music/acestep/checkpoints`, `models/music/adapters` |
| HeartMuLa OSS 3B + HeartCodec | Secondary multilingual generation | No training workflow integrated; inference only | `engines/heartlib`, `models/heartmula/ckpt` |
| BS-RoFormer through audio-separator | Two-stem vocals/instrumental separation | No; inference only | `models/separator` |
| FFmpeg / FFprobe | Media validation, conversion, metadata checks | Not an ML engine | System packages |

The HeartMuLa upstream repository currently provides an inference-oriented release and does not publish a supported end-to-end fine-tuning recipe for the pinned 3B checkpoint. Third-party fine-tuning forks exist, but they are not treated as production-compatible training engines: they are not upstream-supported and have not been verified against the exact pinned checkpoint, tokenizer/codec revisions and output format. They are deliberately excluded rather than presented as reliable training. BS-RoFormer is a separation model and is not a music-generation/dialect model.

No additional proprietary, z.ai-specific or optional third-party engine is introduced. Only the three core engines listed above are part of the runtime set. A dependency's source-code license does not automatically grant rights to its weights or training data.

## What “training” means here

Only ACE-Step currently has a wired, supported training path in this application. It uses the upstream Training V2 fixed CLI and a PEFT LoRA adapter. The workflow is:

1. Import a ZIP containing `manifest.csv` and the matching audio files.
2. Validate every recording with FFprobe, duration/sample-rate/channel checks, SHA-256 duplicate detection, a transcription, caption, language/dialect labels, a traceable license reference, explicit rights-holder permission, and speaker consent when a voice is present.
3. Write the upstream-compatible `dataset.json` (`metadata` + `samples`) and audio/lyrics/caption sidecars into the private dataset directory. The `caption` consumed by the ACE-Step text encoder contains the natural-language description plus language, dialect, instruments, rhythm and maqam. Lyrics are passed in the official sample field. BPM/key/time-signature are retained as metadata; they are not claimed to become learned controls unless the pinned upstream code consumes them.
4. Run the official ACE-Step preprocessing stage to produce model-specific tensor files (`.pt`).
5. Run the official Training V2 LoRA trainer against those tensors and the exact selected base-model variant.
6. Verify that the output includes `final/adapter_config.json` and `final/adapter_model.safetensors`, that the PEFT config declares `LORA`, and record file sizes and SHA-256 digests in `naghm-training-manifest.json`.
7. Preserve training logs, model variant, dataset ID, training options and checkpoint metadata for audit.

For XL checkpoints, the official Training V2 path validator and model loader do not use the same variant lookup table in the pinned upstream source. The installer therefore creates a verified symlink such as `checkpoints/xl_sft -> checkpoints/acestep-v15-xl-sft`. The worker checks that the alias resolves to the exact selected folder and requires `config.json`, a real weight file and `silence_latent.pt` before offering that variant. It passes the official alias (`xl_sft`, `xl_base` or `xl_turbo`) to the trainer so the model loader selects the matching XL silence-latent assets.

Training is blocked unless CUDA is available inside the dedicated ACE-Step Python 3.11 environment and the largest visible GPU has at least 16 GiB VRAM. 20 GiB or more is recommended. This is a gate, not a guarantee that every dataset/model/sequence length will fit; out-of-memory failures remain possible and must be resolved by adjusting batch/sequence settings or provisioning more VRAM.

The training GPU lock serializes training/preprocessing against generation, editing and separation. In managed deployment mode, the worker pauses only the ACE-Step process started by the project launcher, and only after checking its PID, command line, working directory, and isolated process-group ID. The project service is restarted after the training phase and must pass readiness checks before it is considered available again.

## Important adapter activation limitation

The pinned upstream ACE-Step native REST API does not publish a documented request field for selecting a PEFT adapter. Therefore this application verifies and saves the trained LoRA but does **not** claim that normal Naghm generation is using it. The official ACE-Step Gradio adapter loader can load the standard PEFT adapter for manual evaluation. A Naghm generation adapter selector must only be implemented after the upstream native API provides a supported loader or a separately reviewed, pinned upstream integration is added. Do not inject undocumented JSON fields into `/release_task`.

LoKR is intentionally disabled: this build's supported adapter verification and inference workflow is LoRA. Do not change the adapter type to LoKR or label it as loadable by the standard LoRA path.

## Dataset quality controls

- Use only recordings for which the account holder has documented training rights. Uploading an audio file does not establish permission.
- The manifest permission fields are declarations from the dataset provider, not independent proof. An operator must inspect the referenced licenses/contracts and consent evidence before approving a dataset.
- Keep the same song, alternate mix, or same recording session in one split. Do not put near-duplicate takes in train and validation/test sets.
- Keep validation/test tracks out of training tensors. The current import workflow accepts training examples; build a separate held-out evaluation pack and retain it outside the training dataset.
- Do not combine dialects or languages without accurate labels. Label the actual spoken/sung dialect, not just the artist's country or genre.
- Add accurate lyrics/transcripts and captions. Wrong lyrics teach incorrect pronunciation and alignment.
- Annotate maqam, rhythm, instruments and BPM only when verified by a knowledgeable reviewer. These labels are metadata, not proof that the model has learnt the musical concept.
- Do not train on named singers or imitate their voice without explicit, documented authorization. This build does not offer a voice-cloning feature.

## What is not claimed

- No Gulf-specific pronunciation or maqam accuracy is guaranteed by the base checkpoint.
- No model was trained from the supplied small code/UI archive; it contained no training audio corpus or model weights.
- HeartMuLa and BS-RoFormer are inference-only in this build.
- BS-RoFormer separates vocals from accompaniment; it does not guarantee isolated oud, qanun, nay, piano, guitar, or each percussion instrument.
- A checkpoint existing on disk does not prove output quality. Complete native-speaker listening tests, held-out evaluation, license review, and a real-server GPU acceptance run before public launch.

## Required release evidence

For each deployment, archive:

- `engines/engine-lock.json` and dependency lock files;
- CUDA/driver/GPU report from `scripts/check-deployment-host.sh`;
- `scripts/check-local-readiness.sh` output;
- at least one verified generation output created by `scripts/acceptance-generate.sh`;
- a BS-RoFormer test on a representative licensed song, not only a synthetic tone;
- training dataset audit manifest, rights review, run logs, LoRA hashes, and held-out evaluation results if training occurred.
