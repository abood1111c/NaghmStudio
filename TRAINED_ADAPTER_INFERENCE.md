# Trained ACE-Step Adapter Inference

## Runtime flow

The shipped installer pins ACE-Step to commit `2e59c9d00d62c86ddb3d3b779203a20663f001f7`. That exact source revision contains the native LoRA REST router in `acestep/api/http/lora_routes.py`: `POST /v1/lora/load`, `POST /v1/lora/scale`, `POST /v1/lora/toggle`, and `GET /v1/lora/status`. The worker uses the matching request fields (`lora_path`, `adapter_name`, `scale`, and `use_lora`) and does not depend on a separate inference engine or hosted API.

1. The operator imports a rights-cleared training archive, preprocesses it, and completes the official ACE-Step Training V2 LoRA run.
2. The worker publishes a run to the shared adapter catalog only after it has verified `final/adapter_config.json` and `final/adapter_model.safetensors`.
3. The Studio generation form lists the verified adapter by its training dataset name. The base ACE-Step model remains the default choice.
4. When a user selects a trained adapter, the web server sends only its UUID (`adapterId`) to the worker. It never accepts an arbitrary filesystem path from the browser.
5. The worker resolves the UUID to `models/music/adapters/<adapter-id>/final`, checks the adapter files and the adapter's training base variant, then sends the **directory** path to ACE-Step `POST /v1/lora/load` with a stable adapter name. ACE-Step expects the directory containing both PEFT files; the `.safetensors` file itself is not the `lora_path` value.
6. The worker sets the selected adapter's scale in the supported 0.0–1.0 range, enables it with `{"use_lora": true}`, then checks `GET /v1/lora/status` to confirm exactly that adapter is loaded, enabled, and has the requested scale. Only then does it submit the `/release_task` generation request.
7. Selecting the base model after a trained adapter was active, or switching between adapters, restarts only the ACE-Step process managed by `scripts/start-local-services.sh`. This gives the process a clean model state instead of relying on a potentially stale in-memory unload operation.

## Runtime prerequisites

- Start services with `bash scripts/start-local-services.sh`; it sets `ACESTEP_SERVICE_MANAGED=1` and records the managed ACE-Step process ID.
- The installed ACE-Step checkout must match the pinned revision and expose `GET /v1/lora/status`, `POST /v1/lora/load`, `POST /v1/lora/scale`, and `POST /v1/lora/toggle`. The worker probes runtime support; the UI leaves trained adapters unavailable when the status endpoint is missing, and generation fails closed if any required load/control route fails.
- LoRA loading requires ACE-Step quantization to be disabled. Do not enable INT8 quantization for the selected ACE-Step service.
- The adapter must have been trained against the same ACE-Step base variant configured by `ACESTEP_MODEL` / `ACESTEP_CONFIG_PATH`.
- Do not expose the ACE-Step REST port publicly. Only the authenticated Express server can call the private worker.

## Fail-closed behavior

- Incomplete, unverified, or failed training runs are not listed.
- Arbitrary paths and unknown run IDs are rejected.
- A base-model mismatch prevents loading.
- If ACE-Step cannot confirm the selected adapter is the only loaded adapter, is enabled, and has the requested scale, no generation task is submitted.
- If clean switching cannot be performed by the project-managed service, generation fails rather than risk mixing old and new adapter weights.

## Verification

Run `npm run verify` and `npm run build` on the target host after installing dependencies. Then complete a real training run and generate one short test song with (a) the base model and (b) the trained adapter. Compare the recorded `adapter_id`, `adapter_weights_sha256`, and ACE-Step service logs. Audio-quality and GPU acceptance must be performed on the actual z.ai GPU host; source-level tests cannot prove musical improvement or GPU inference.
