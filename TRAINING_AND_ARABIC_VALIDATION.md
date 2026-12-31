# Training data and Arabic/Gulf acceptance

The supplied archives contained application code and UI, but not model weights or a rights-cleared singing/music corpus. No dialect or voice model is claimed to have been trained from those archives.

## Data admission workflow

The operator-only Training page accepts a ZIP containing exactly one `manifest.csv` and its referenced audio recordings. The manifest requires filename, transcript/lyrics, descriptive caption, language, dialect, vocal-presence flag, speaker consent for voice recordings, rights-holder permission, training permission and a traceable license reference. Optional annotations include instruments, rhythm, maqam, BPM, key and time signature.

The import validator checks safe archive paths and archive expansion limits, supported audio extension, FFprobe-decodable audio, 2–600 second duration, sample rate of at least 16 kHz, mono/stereo channels, duplicate SHA-256, transcripts for vocal tracks and required rights/consent declarations. It creates the official Training V2 `dataset.json` manifest with a `metadata` block and `samples` array, plus audio/lyrics/caption sidecars. Language, actual dialect, instruments, rhythm and maqam are included in the sample caption that the text-encoding stage reads; BPM/key/time signature are passed as metadata and are not asserted to be direct conditioning. This step validates and stages source data; it does **not** train weights or create model tensors. Permission fields are declarations and must be independently checked by the operator against actual license/consent evidence.

## Official ACE-Step training path

1. Import a rights-cleared training ZIP using a verified operator account listed in `NAGHM_TRAINING_ADMIN_EMAILS`.
2. Select the exact ACE-Step base checkpoint variant that will be used for training. For XL models, the installer creates a verified `xl_sft` / `xl_base` / `xl_turbo` symlink alias to the selected full model folder; this is required because the Training V2 CLI validator and model loader use different variant resolution tables. The worker rejects missing or mismatched aliases.
3. Run the upstream ACE-Step Training V2 preprocessing stage. This creates model-specific `.pt` tensors; the worker verifies that tensor files exist before recording tensor readiness.
4. Start the upstream fixed Training V2 PEFT LoRA trainer with bounded epochs, batch size, gradient accumulation, learning rate, rank, alpha, dropout, gradient-checkpointing and encoder-offload options.
5. Verify `final/adapter_config.json`, `final/adapter_model.safetensors`, `peft_type=LORA`, file sizes and SHA-256 hashes. Save the training run manifest and logs.
6. Evaluate the resulting adapter using the official ACE-Step adapter-loading route and a held-out validation/test pack. The current Naghm native REST generation path does not automatically load the verified adapter; it must not be represented as active until a documented upstream activation API is integrated and tested.

The GPU must be visible from the dedicated ACE-Step Python 3.11 environment. The application enforces a 16 GiB minimum VRAM training gate and recommends 20 GiB or more. This threshold is not a universal guarantee that all combinations of model variant, sample length, batch size or LoRA rank will fit. The GPU lock prevents preprocessing/training from overlapping with local generation, editing or separation. In managed mode, only the project's own verified ACE-Step service process group is paused and restarted.

Only ACE-Step has a supported integrated training workflow. HeartMuLa is inference-only in this release because the pinned official release does not provide a verified end-to-end fine-tuning recipe. BS-RoFormer is an inference/source-separation engine, not a generator or dialect model. Third-party HeartMuLa fine-tuning forks are not integrated because their compatibility and training quality have not been validated against the official pinned model/codec/tokenizer.

## Arabic/Gulf evaluation plan

ACE-Step's upstream language inventory includes Arabic (`ar`). This is a language option, not proof that a generic checkpoint pronounces Najdi, Hijazi, Kuwaiti, Bahraini, Qatari, Emirati or Omani dialects correctly. Prompt tags such as Samri or Khabeiti do not train these rhythms or certify musical authenticity.

Keep an isolated held-out test set for each dialect, singer consent group and recording session. Prevent overlap of the same song, alternate mix, performance or near-duplicate takes across training and evaluation. Have native speakers and musicians rate consonant articulation, short/long vowels, hamza, emphatic consonants, stress, intelligibility, lyric alignment, melody/rhythm consistency, maqam phrasing and instrument timbre. Set acceptance thresholds before evaluation. Do not market a dialect as validated until rights review and independent evaluation pass.
