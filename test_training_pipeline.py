"""Training corpus and adapter artifact integrity tests; all run offline."""
from __future__ import annotations

import csv
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKER_ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("NAGHM_INTERNAL_TOKEN", "test-only-naghm-worker-token")
os.environ.setdefault("NAGHM_WORKER_DATA", str(PROJECT_ROOT / ".test-worker-data"))
os.environ.setdefault("NAGHM_AUDIO_OUTPUT", str(PROJECT_ROOT / ".test-worker-audio"))
os.environ.setdefault("NAGHM_STEMS_OUTPUT", str(PROJECT_ROOT / ".test-worker-stems"))
os.environ.setdefault("NAGHM_MODEL_DIR", str(PROJECT_ROOT / ".test-worker-models"))
sys.path.insert(0, str(WORKER_ROOT))

import app.main as worker  # noqa: E402


def _make_test_wav(path: Path, duration: float = 3.0) -> None:
    import subprocess
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", str(path),
    ], check=True, timeout=30)


def test_training_zip_rejects_path_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../escape.txt", "bad")
    with pytest.raises(ValueError, match="traversal"):
        worker._extract_training_zip(archive, tmp_path / "expanded")
    assert not (tmp_path.parent / "escape.txt").exists()


def test_training_zip_extracts_one_manifest_safely(tmp_path: Path) -> None:
    archive = tmp_path / "corpus.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("dataset/manifest.csv", "filename,transcript\n")
        zf.writestr("dataset/audio/track.wav", b"RIFF" + b"0" * 64)
    manifest, audio_root = worker._extract_training_zip(archive, tmp_path / "expanded")
    assert manifest.name == "manifest.csv"
    assert manifest.parent == audio_root
    assert (audio_root / "audio" / "track.wav").is_file()


def test_lora_artifact_verifier_requires_exact_peft_pair(tmp_path: Path) -> None:
    output = tmp_path / "out"
    final = output / "final"
    final.mkdir(parents=True)
    (final / "training_state.pt").write_bytes(b"optimizer" * 400)
    assert worker._verified_lora_artifact(output) is None
    (final / "adapter_config.json").write_text(json.dumps({"peft_type": "LORA", "r": 8, "target_modules": ["q_proj"]}))
    (final / "adapter_model.safetensors").write_bytes(b"weights" * 512)
    artifact = worker._verified_lora_artifact(output)
    assert artifact is not None
    assert artifact["peft_type"] == "LORA"
    assert artifact["rank"] == 8
    assert len(artifact["weights_sha256"]) == 64


def test_lora_artifact_verifier_rejects_wrong_adapter_type(tmp_path: Path) -> None:
    final = tmp_path / "out" / "final"
    final.mkdir(parents=True)
    (final / "adapter_config.json").write_text(json.dumps({"peft_type": "LOKR"}))
    (final / "adapter_model.safetensors").write_bytes(b"weights" * 512)
    assert worker._verified_lora_artifact(final.parent) is None


def test_manifest_validator_builds_real_ace_step_sidecar_layout(tmp_path: Path) -> None:
    import subprocess
    audio_root = tmp_path / "audio"
    audio_root.mkdir()
    wav = audio_root / "khaleeji.wav"
    _make_test_wav(wav)
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "filename", "transcript", "caption", "language", "dialect", "contains_voice",
            "speaker_consent", "rights_holder_permission", "license_reference", "training_permission",
            "instruments", "rhythm", "maqam", "bpm", "keyscale", "timesignature",
        ])
        writer.writeheader()
        writer.writerow({
            "filename": "khaleeji.wav", "transcript": "يا ليل", "caption": "Clear vocal and oud arrangement",
            "language": "ar", "dialect": "Khaleeji", "contains_voice": "yes", "speaker_consent": "yes",
            "rights_holder_permission": "yes", "license_reference": "permission-record-001",
            "training_permission": "yes", "instruments": "oud; mirwas", "rhythm": "samri",
            "maqam": "hijaz", "bpm": "100", "keyscale": "D minor", "timesignature": "4/4",
        })
    audit = tmp_path / "audit.jsonl"
    ace_dir = tmp_path / "ace-dataset"
    result = subprocess.run([
        sys.executable, str(PROJECT_ROOT / "scripts" / "validate-training-manifest.py"),
        "--audio-root", str(audio_root), "--csv", str(manifest), "--output", str(audit),
        "--ace-output-dir", str(ace_dir),
    ], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    audio_files = list(ace_dir.glob("track-*.wav"))
    assert len(audio_files) == 1
    stem = audio_files[0].stem
    assert (ace_dir / f"{stem}.lyrics.txt").read_text(encoding="utf-8") == "يا ليل"
    caption = (ace_dir / f"{stem}.caption.txt").read_text(encoding="utf-8")
    assert "Dialect: Khaleeji" in caption and "Rhythm: samri" in caption
    sidecar = json.loads((ace_dir / f"{stem}.json").read_text(encoding="utf-8"))
    assert sidecar["language"] == "ar"
    assert sidecar["is_instrumental"] is False
    assert sidecar["license_reference"] == "permission-record-001"
    dataset_json = json.loads((ace_dir / "dataset.json").read_text(encoding="utf-8"))
    assert dataset_json["metadata"]["num_samples"] == 1
    assert dataset_json["samples"][0]["audio_path"] == audio_files[0].name
    assert dataset_json["samples"][0]["lyrics"] == "يا ليل"
    assert "Dialect: Khaleeji" in dataset_json["samples"][0]["caption"]

    # This is the actual Training V2 manifest; sidecars alone are not enough for
    # the CLI preprocessing path. Verify the exact fields that reach ACE-Step.
    dataset = json.loads((ace_dir / "dataset.json").read_text(encoding="utf-8"))
    assert dataset["metadata"]["genre_ratio"] == 0
    assert dataset["metadata"]["num_samples"] == 1
    assert len(dataset["samples"]) == 1
    sample = dataset["samples"][0]
    assert sample["lyrics"] == "يا ليل"
    assert sample["raw_lyrics"] == "يا ليل"
    assert sample["language"] == "ar" and sample["dialect"] == "Khaleeji"
    assert sample["is_instrumental"] is False
    assert sample["bpm"] == 100
    assert sample["keyscale"] == "D minor"
    assert sample["timesignature"] == "4/4"
    assert "Dialect: Khaleeji" in sample["caption"]
    assert "Instruments: oud; mirwas" in sample["caption"]
    assert "Rhythm: samri" in sample["caption"]
    assert "Maqam: hijaz" in sample["caption"]
    assert (ace_dir / sample["audio_path"]).is_file()


def test_managed_process_group_detection_sees_current_test_process() -> None:
    # Process discovery is used before signalling a managed ACE-Step group; this must not omit live PIDs.
    assert os.getpid() in worker._live_process_group_members(os.getpgrp())


def test_training_refuses_to_touch_an_unverified_live_acestep_pid(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    pidfile = tmp_path / "acestep-api.pid"
    pidfile.write_text(str(os.getpid()), encoding="ascii")
    monkeypatch.setattr(worker, "ACESTEP_SERVICE_MANAGED", True)
    monkeypatch.setattr(worker, "ACESTEP_API_PID_FILE", pidfile)
    monkeypatch.setattr(worker, "_process_matches_managed_acestep", lambda _pid: False)

    async def not_ready():
        return {"ready": False, "error": "service starting"}

    monkeypatch.setattr(worker, "_probe_ace", not_ready)
    with pytest.raises(RuntimeError, match="is alive"):
        asyncio.run(worker._pause_acestep_for_training())
    assert pidfile.exists(), "An unverified live process PID file must not be erased or signalled."


def test_training_commands_use_official_dataset_json_and_upstream_xl_alias(tmp_path: Path, monkeypatch) -> None:
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    (prepared / "dataset.json").write_text(json.dumps({"samples": []}), encoding="utf-8")
    tensor_dir = tmp_path / "tensor output"
    monkeypatch.setattr(worker, "ACESTEP_PYTHON", Path("/opt/naghm/ace/.venv/bin/python"))
    monkeypatch.setattr(worker, "ACESTEP_CHECKPOINTS_ROOT", Path("/opt/naghm/models/acestep"))
    command = worker._build_training_preprocess_command("xl_sft", prepared, tensor_dir, 240)
    assert "--dataset-json" in command
    assert str((prepared / "dataset.json").resolve()) == command[command.index("--dataset-json") + 1]
    assert "xl_sft" == command[command.index("--model-variant") + 1]
    assert "--audio-dir" in command and "--tensor-output" in command

    training = worker._build_training_lora_command(
        "xl_sft", tensor_dir, tmp_path / "adapter",
        {"epochs": 20, "batch_size": 1, "gradient_accumulation": 4, "learning_rate": 0.0001,
         "seed": 42, "save_every": 5, "rank": 16, "alpha": 32, "dropout": 0.05,
         "offload_encoder": True, "gradient_checkpointing": True},
        "00000000-0000-0000-0000-000000000001",
    )
    assert training[training.index("--model-variant") + 1] == "xl_sft"
    assert training[training.index("--adapter-type") + 1] == "lora"


def test_training_variant_paths_are_compatible_with_upstream_cli() -> None:
    assert worker.ACE_TRAINING_CLI_VARIANTS["xl_sft"] == "xl_sft"
    assert worker.ACE_TRAINING_CLI_VARIANTS["xl_base"] == "xl_base"
    assert worker.ACE_TRAINING_CLI_VARIANTS["xl_turbo"] == "xl_turbo"
    assert worker.ACE_TRAINING_CLI_VARIANTS["sft"] == "sft"
    assert worker.ACE_TRAINING_CLI_VARIANTS["base"] == "base"


def test_training_cli_readiness_checks_every_command_flag(tmp_path: Path, monkeypatch) -> None:
    python_path = tmp_path / "python"
    python_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    repo = tmp_path / "ACE-Step-1.5"
    cli = repo / "acestep" / "training_v2" / "cli"
    cli.mkdir(parents=True)
    (cli / "train_fixed.py").write_text("# cli present", encoding="utf-8")
    monkeypatch.setattr(worker, "ACESTEP_PYTHON", python_path)
    monkeypatch.setattr(worker, "ACESTEP_REPO", repo)
    monkeypatch.setattr(worker, "_training_cli_ready_cache", None)

    complete_help = " ".join((
        "--plain --yes --preprocess --checkpoint-dir --model-variant --device --precision",
        "--audio-dir --dataset-json --tensor-output --max-duration --dataset-dir --output-dir --epochs",
        "--batch-size --gradient-accumulation --learning-rate --seed --save-every",
        "--adapter-type --rank --alpha --dropout --gradient-checkpointing",
        "--no-gradient-checkpointing --offload-encoder --no-offload-encoder --log-dir",
    ))
    monkeypatch.setattr(worker, "_run_probe", lambda *_args, **_kwargs: (True, complete_help))
    assert worker._training_script_ready() is True

    monkeypatch.setattr(worker, "_training_cli_ready_cache", None)
    incomplete_help = complete_help.replace("--no-offload-encoder", "").replace("--dataset-json", "")
    monkeypatch.setattr(worker, "_run_probe", lambda *_args, **_kwargs: (True, incomplete_help))
    assert worker._training_script_ready() is False


def test_xl_checkpoint_readiness_requires_alias_to_resolve_exact_selected_checkpoint(tmp_path: Path, monkeypatch) -> None:
    checkpoints = tmp_path / "checkpoints"
    selected = checkpoints / "acestep-v15-xl-sft"
    selected.mkdir(parents=True)
    (selected / "config.json").write_text("{}", encoding="utf-8")
    (selected / "silence_latent.pt").write_bytes(b"latent")
    (selected / "model.safetensors").write_bytes(b"x" * (1024 * 1024 + 1))
    monkeypatch.setattr(worker, "ACESTEP_CHECKPOINTS_ROOT", checkpoints)

    # An alias pointing to the exact selected XL directory is accepted.
    (checkpoints / "xl_sft").symlink_to("acestep-v15-xl-sft", target_is_directory=True)
    assert worker._checkpoint_ready("xl_sft") is True

    # A stale/mismatched alias must not accidentally train against another XL variant.
    (checkpoints / "xl_sft").unlink()
    wrong = checkpoints / "acestep-v15-xl-base"
    wrong.mkdir()
    (checkpoints / "xl_sft").symlink_to("acestep-v15-xl-base", target_is_directory=True)
    assert worker._checkpoint_ready("xl_sft") is False

    # Missing aliases are a hard readiness failure, not an implicit path fallback.
    (checkpoints / "xl_sft").unlink()
    assert worker._checkpoint_ready("xl_sft") is False

def _make_shared_ace_asset(root: Path, directory: str, *, tokenizer: bool = False) -> None:
    target = root / directory
    target.mkdir(parents=True, exist_ok=True)
    (target / "config.json").write_text("{}", encoding="utf-8")
    (target / "model.safetensors").write_bytes(b"x" * (1024 * 1024 + 1))
    if tokenizer:
        (target / "tokenizer.json").write_text("{}", encoding="utf-8")


def test_training_preprocessing_requires_vae_text_encoder_and_tokenizer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(worker, "ACESTEP_CHECKPOINTS_ROOT", tmp_path)
    _make_shared_ace_asset(tmp_path, "vae")
    _make_shared_ace_asset(tmp_path, "Qwen3-Embedding-0.6B", tokenizer=True)
    status = worker._ace_training_shared_assets_status()
    assert status["all_ready"] is True
    assert status["vae_ready"] and status["text_encoder_ready"] and status["tokenizer_ready"]


def test_training_preprocessing_fails_closed_when_shared_audio_vae_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(worker, "ACESTEP_CHECKPOINTS_ROOT", tmp_path)
    _make_shared_ace_asset(tmp_path, "Qwen3-Embedding-0.6B", tokenizer=True)
    status = worker._ace_training_shared_assets_status()
    assert status["all_ready"] is False
    assert status["vae_ready"] is False


def test_training_preprocessing_fails_closed_when_qwen_tokenizer_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(worker, "ACESTEP_CHECKPOINTS_ROOT", tmp_path)
    _make_shared_ace_asset(tmp_path, "vae")
    _make_shared_ace_asset(tmp_path, "Qwen3-Embedding-0.6B", tokenizer=False)
    status = worker._ace_training_shared_assets_status()
    assert status["all_ready"] is False
    assert status["text_encoder_ready"] is True
    assert status["tokenizer_ready"] is False



def _insert_verified_adapter_run(tmp_path: Path, monkeypatch, *, status: str = "succeeded") -> tuple[str, Path]:
    import uuid
    run_id = str(uuid.uuid4())
    dataset_id = str(uuid.uuid4())
    model_root = tmp_path / "models"
    adapter_root = model_root / "adapters"
    output_dir = adapter_root / run_id
    final_dir = output_dir / "final"
    final_dir.mkdir(parents=True)
    (final_dir / "adapter_config.json").write_text(
        json.dumps({"peft_type": "LORA", "r": 8, "target_modules": ["q_proj"]}),
        encoding="utf-8",
    )
    (final_dir / "adapter_model.safetensors").write_bytes(b"trained-lora-weights" * 256)

    db_path = tmp_path / "adapter-test.sqlite3"
    monkeypatch.setattr(worker, "DB_PATH", db_path)
    monkeypatch.setattr(worker, "MODEL_DIR", model_root)
    worker._init_db()
    now = "2026-12-31T00:00:00+00:00"
    with worker._db() as conn:
        conn.execute(
            """INSERT INTO training_datasets(
                id,name,source_dir,prepared_dir,audit_manifest,track_count,total_duration_sec,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (dataset_id, "Khaleeji songs training", str(tmp_path), str(tmp_path), str(tmp_path / "audit.jsonl"), 2, 180.0, now, now),
        )
        conn.execute(
            """INSERT INTO training_runs(
                id,dataset_id,phase,status,config_json,command_json,output_dir,log_path,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (run_id, dataset_id, "train", status,
             json.dumps({"adapter_type": "lora", "model_variant": "xl_sft"}), "[]",
             str(output_dir), str(tmp_path / "training.log"), now, now),
        )
    return run_id, output_dir


def test_trained_adapter_catalog_only_lists_verified_successful_runs(tmp_path: Path, monkeypatch) -> None:
    run_id, output_dir = _insert_verified_adapter_run(tmp_path, monkeypatch)
    rows = worker._adapter_catalog_rows()
    assert len(rows) == 1
    assert rows[0]["id"] == run_id
    assert rows[0]["name"] == "Khaleeji songs training"
    assert rows[0]["model_variant"] == "xl_sft"
    assert rows[0]["rank"] == 8
    assert len(rows[0]["weights_sha256"]) == 64

    resolved = worker._resolve_trained_adapter(run_id)
    assert resolved["output_dir"] == output_dir
    assert resolved["adapter_dir"] == output_dir / "final"
    assert resolved["weights_path"].name == "adapter_model.safetensors"


def test_trained_adapter_catalog_excludes_failed_or_symlinked_runs(tmp_path: Path, monkeypatch) -> None:
    run_id, output_dir = _insert_verified_adapter_run(tmp_path, monkeypatch, status="failed")
    assert worker._adapter_catalog_rows() == []
    with pytest.raises(RuntimeError, match="did not succeed"):
        worker._resolve_trained_adapter(run_id)

    with worker._db() as conn:
        conn.execute("UPDATE training_runs SET status='succeeded' WHERE id=?", (run_id,))
    output_dir.rename(output_dir.with_name(output_dir.name + "-real"))
    output_dir.symlink_to(output_dir.with_name(output_dir.name + "-real"), target_is_directory=True)
    assert worker._adapter_catalog_rows() == []
    with pytest.raises(RuntimeError, match="path"):
        worker._resolve_trained_adapter(run_id)


def test_ace_lora_status_parser_reads_pinned_rest_schema() -> None:
    status = worker._ace_adapter_status_data({
        "data": {
            "lora_loaded": True,
            "use_lora": True,
            "adapters": ["adapter-1"],
            "scales": {"adapter-1": 0.75},
            "active_adapter": "adapter-1",
        },
        "code": 200,
        "error": None,
    })
    assert status["loaded_names"] == {"adapter-1"}
    assert status["lora_loaded"] is True
    assert status["use_lora"] is True
    assert status["scales"] == {"adapter-1": 0.75}


def test_generation_loads_adapter_through_pinned_ace_rest_contract(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    run_id, output_dir = _insert_verified_adapter_run(tmp_path, monkeypatch)
    monkeypatch.setattr(worker, "ACE_MODEL", "acestep-v15-xl-sft")
    monkeypatch.setattr(worker, "ACE_URL", "http://127.0.0.1:8001")
    monkeypatch.setattr(worker, "_ace_headers", lambda: {"Content-Type": "application/json"})
    state = {"lora_loaded": False, "use_lora": False, "adapters": [], "scales": {}}
    calls: list[tuple[str, dict | None]] = []

    class FakeResponse:
        status_code = 200
        def __init__(self, payload: dict):
            self.payload = payload
        def json(self):
            return {"data": self.payload, "code": 200, "error": None}
        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass
        async def get(self, url: str, **_kwargs):
            assert url.endswith("/v1/lora/status")
            return FakeResponse(dict(state))
        async def post(self, url: str, *, json: dict, **_kwargs):
            calls.append((url.rsplit("/", 1)[-1], dict(json)))
            if url.endswith("/v1/lora/load"):
                assert json["lora_path"] == str(output_dir / "final")
                assert (Path(json["lora_path"]) / "adapter_config.json").is_file()
                assert (Path(json["lora_path"]) / "adapter_model.safetensors").is_file()
                state.update({"lora_loaded": True, "adapters": [json["adapter_name"]]})
            elif url.endswith("/v1/lora/scale"):
                state["scales"][json["adapter_name"]] = json["scale"]
            elif url.endswith("/v1/lora/toggle"):
                assert "use_lora" in json and "enabled" not in json
                state["use_lora"] = json["use_lora"]
            else:
                raise AssertionError(f"Unexpected ACE-Step route: {url}")
            return FakeResponse({"message": "ok"})
        async def aclose(self):
            return None

    monkeypatch.setattr(worker.httpx, "AsyncClient", FakeAsyncClient)
    activated = asyncio.run(worker._activate_ace_adapter(run_id, 0.8))
    assert activated["id"] == run_id
    assert activated["loaded"] is True
    assert activated["scale"] == 0.8
    assert [name for name, _ in calls] == ["load", "scale", "toggle"]
    assert calls[-1][1] == {"use_lora": True}


def test_generation_blocks_adapter_switch_when_ace_service_is_unmanaged(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    run_id, _ = _insert_verified_adapter_run(tmp_path, monkeypatch)
    monkeypatch.setattr(worker, "ACE_MODEL", "acestep-v15-xl-sft")
    monkeypatch.setattr(worker, "ACESTEP_SERVICE_MANAGED", False)

    class FakeResponse:
        status_code = 200
        def json(self):
            return {"data": {"lora_loaded": True, "use_lora": True, "adapters": ["another-adapter"]}}
        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **_kwargs): pass
        async def get(self, *_args, **_kwargs): return FakeResponse()
        async def aclose(self): return None

    monkeypatch.setattr(worker.httpx, "AsyncClient", FakeAsyncClient)
    with pytest.raises(RuntimeError, match="requires ACESTEP_SERVICE_MANAGED=1"):
        asyncio.run(worker._activate_ace_adapter(run_id, 1.0))


def test_base_generation_does_not_require_lora_routes(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    class FakeAsyncClient:
        def __init__(self, **_kwargs): pass
        async def get(self, *_args, **_kwargs):
            class MissingRoute:
                status_code = 404
            return MissingRoute()
        async def aclose(self): return None

    monkeypatch.setattr(worker.httpx, "AsyncClient", FakeAsyncClient)
    state = asyncio.run(worker._activate_ace_adapter(None))
    assert state["id"] is None
    assert state["loaded"] is False
