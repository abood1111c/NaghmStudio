"""Offline safety tests for Naghm Studio's local music worker."""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKER_ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("NAGHM_INTERNAL_TOKEN", "test-only-naghm-worker-token")
os.environ.setdefault("NAGHM_WORKER_DATA", str(PROJECT_ROOT / ".test-worker-data"))
os.environ.setdefault("NAGHM_AUDIO_OUTPUT", str(PROJECT_ROOT / ".test-worker-audio"))
os.environ.setdefault("NAGHM_STEMS_OUTPUT", str(PROJECT_ROOT / ".test-worker-stems"))
os.environ.setdefault("NAGHM_MODEL_DIR", str(PROJECT_ROOT / ".test-worker-models"))
sys.path.insert(0, str(WORKER_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import app.main as worker  # noqa: E402

client = TestClient(worker.app)
HEADERS = {"Authorization": "Bearer test-only-naghm-worker-token"}


def test_health_is_local_worker_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "naghm-local-music-worker"


def test_protected_engine_report_requires_internal_token() -> None:
    response = client.get("/api/v1/engines")
    assert response.status_code == 401


def test_non_core_separator_profiles_are_rejected() -> None:
    response = client.post(
        "/api/v1/stems/separate",
        headers=HEADERS,
        files={"file": ("audio.wav", b"0" * 2048, "audio/wav")},
        data={"profile": "four_stem"},
    )
    assert response.status_code == 422


def test_worker_rejects_remote_inference_hosts() -> None:
    assert worker._local_only_url("http://127.0.0.1:8001")
    assert worker._local_only_url("http://acestep:8001")
    assert not worker._local_only_url("https://music-api.example.com")


def test_heartmula_default_repo_is_inside_project_engines() -> None:
    expected = (PROJECT_ROOT / "engines" / "heartlib").resolve()
    assert worker.HEARTMULA_REPO == expected


def test_generate_request_rejects_invalid_duration_and_cover_strength() -> None:
    from pydantic import ValidationError

    base = {"title": "Test song", "prompt": "A detailed test music prompt", "lyrics": "hello"}
    try:
        worker.GenerateRequest(**base, duration_sec=601)
        raise AssertionError("duration over 600 seconds should be rejected")
    except ValidationError:
        pass
    try:
        worker.GenerateRequest(**base, audio_cover_strength=1.5)
        raise AssertionError("cover strength over 1.0 should be rejected")
    except ValidationError:
        pass


def test_edit_rejects_sources_outside_ace_step_duration_range(monkeypatch) -> None:
    async def ready_ace():
        return {"ready": True}

    monkeypatch.setattr(worker, "_probe_ace", ready_ace)
    monkeypatch.setattr(worker, "_run_probe", lambda *args, **kwargs: (True, '{"format":{"duration":"720.1"}}'))
    response = client.post(
        "/api/v1/edit",
        headers=HEADERS,
        files={"file": ("too-long.wav", b"a" * 2048, "audio/wav")},
        data={"title": "Test edit", "prompt": "Change the arrangement with more oud", "task_type": "cover"},
    )
    assert response.status_code == 422
    assert "10 seconds" in response.json()["detail"]


def test_repaint_end_cannot_exceed_source_duration(monkeypatch) -> None:
    async def ready_ace():
        return {"ready": True}

    monkeypatch.setattr(worker, "_probe_ace", ready_ace)
    monkeypatch.setattr(worker, "_run_probe", lambda *args, **kwargs: (True, '{"format":{"duration":"20.0"}}'))
    response = client.post(
        "/api/v1/edit",
        headers=HEADERS,
        files={"file": ("source.wav", b"a" * 2048, "audio/wav")},
        data={"title": "Test edit", "prompt": "Change the chorus with new drums", "task_type": "repaint", "repainting_start": "3", "repainting_end": "25"},
    )
    assert response.status_code == 422
    assert "cannot exceed" in response.json()["detail"]


def test_legacy_training_endpoint_is_not_exposed() -> None:
    # Training must go through dataset validation -> official preprocessing -> Training V2.
    response = client.post("/api/v1/training/ace-step/lora", headers=HEADERS, json={})
    assert response.status_code == 404


def test_lokr_is_rejected_because_supported_inference_path_is_lora_only() -> None:
    response = client.post("/api/v1/training/start", headers=HEADERS, json={"adapter_type": "lokr"})
    assert response.status_code in {404, 422}


def test_unverified_lokr_training_route_is_not_exposed() -> None:
    response = client.post("/api/v1/training/ace-step/lokr", headers=HEADERS, json={})
    assert response.status_code == 404


def test_complete_edit_is_blocked_for_default_xl_sft(monkeypatch) -> None:
    monkeypatch.setattr(worker, "ACE_MODEL", "acestep-v15-xl-sft")
    response = client.post(
        "/api/v1/edit",
        headers=HEADERS,
        files={"file": ("source.wav", b"a" * 2048, "audio/wav")},
        data={"title": "Complete test", "prompt": "Continue the instrumental", "task_type": "complete"},
    )
    assert response.status_code == 409
    assert "XL-Base" in response.json()["detail"]


def test_heartmula_readiness_requires_official_generation_assets(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "heartlib"
    script = repo / "examples" / "run_music_generation.py"
    script.parent.mkdir(parents=True)
    script.write_text("# test fixture", encoding="utf-8")
    checkpoints = tmp_path / "ckpt"
    (checkpoints / "HeartMuLa-oss-3B").mkdir(parents=True)
    (checkpoints / "HeartCodec-oss").mkdir(parents=True)
    for name in ("HeartMuLa-oss-3B/model.safetensors", "HeartCodec-oss/codec.safetensors"):
        file = checkpoints / name
        file.write_bytes(b"x" * (1024 * 1024 + 1))
    py = tmp_path / "python"
    py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    py.chmod(0o755)

    monkeypatch.setattr(worker, "HEARTMULA_REPO", repo)
    monkeypatch.setattr(worker, "HEARTMULA_CHECKPOINTS", checkpoints)
    monkeypatch.setattr(worker, "HEARTMULA_PYTHON", str(py))
    monkeypatch.setattr(worker, "_run_probe", lambda *args, **kwargs: (True, "CUDA available"))

    report = worker._probe_heartmula()
    assert report["mula_weights_ready"]
    assert report["codec_weights_ready"]
    assert not report["generation_assets_ready"]
    assert not report["ready"]

    for name in ("config.json", "gen_config.json", "tokenizer.json"):
        (checkpoints / name).write_text("{}", encoding="utf-8")
    report = worker._probe_heartmula()
    assert report["generation_assets_ready"]
    assert report["ready"]


def test_separator_readiness_requires_cuda_execution_provider(tmp_path, monkeypatch) -> None:
    model_dir = tmp_path / "separator"
    model_dir.mkdir()
    (model_dir / worker.SEPARATOR_MODEL).write_bytes(b"weights")
    monkeypatch.setattr(worker, "SEPARATOR_MODEL_DIR", model_dir)
    monkeypatch.setattr(worker, "SEPARATOR_BIN", "/fake/audio-separator")

    def fake_probe(command, **kwargs):
        if command[0] == "/fake/audio-separator":
            return True, "ONNX Runtime CPUExecutionProvider available"
        return True, "2.6.0\nTrue"

    monkeypatch.setattr(worker, "_run_probe", fake_probe)
    report = worker._probe_separator()
    assert report["cli_ready"]
    assert report["model_ready"]
    assert report["torch_cuda_ready"]
    assert not report["cuda_provider_ready"]
    assert not report["ready"]

    def fake_cuda_probe(command, **kwargs):
        if command[0] == "/fake/audio-separator":
            return True, "ONNXruntime has CUDAExecutionProvider available, enabling acceleration"
        return True, "2.6.0\nTrue"

    monkeypatch.setattr(worker, "_run_probe", fake_cuda_probe)
    report = worker._probe_separator()
    assert report["cuda_provider_ready"]
    assert report["torch_cuda_ready"]
    assert report["ready"]
    assert report["profiles"]["two_stem"]["ready"]


def test_model_asset_sha_manifest_build_verify_and_tamper_detection(tmp_path, monkeypatch) -> None:
    import importlib.util

    script = PROJECT_ROOT / "scripts" / "hash-model-assets.py"
    spec = importlib.util.spec_from_file_location("naghm_hash_model_assets", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    roots = []
    for index in range(7):
        folder = tmp_path / f"core-{index}"
        folder.mkdir()
        (folder / f"asset-{index}.safetensors").write_bytes((f"official-weight-{index}" * 20).encode())
        roots.append((f"core-{index}", folder))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "MANIFEST", tmp_path / "checkpoint-sha256.json")
    monkeypatch.setattr(module, "candidate_roots", lambda: roots)

    assert module.build() == 0
    assert module.verify() == 0
    (roots[0][1] / "asset-0.safetensors").write_bytes(b"tampered-model-file")
    assert module.verify() == 1


def test_separator_endpoint_rejects_cpu_only_runtime_even_when_cli_and_weights_exist(monkeypatch) -> None:
    monkeypatch.setattr(worker, "_training_gpu_busy", lambda: False)
    monkeypatch.setattr(worker, "_probe_separator", lambda: {
        "ready": False,
        "cli_ready": True,
        "cuda_provider_ready": False,
        "torch_cuda_ready": False,
        "model_ready": True,
        "profiles": {"two_stem": {"ready": False}},
    })
    response = client.post(
        "/api/v1/stems/separate",
        headers=HEADERS,
        files={"file": ("audio.wav", b"x" * 2048, "audio/wav")},
    )
    assert response.status_code == 503
    assert "CUDAExecutionProvider" in response.json()["detail"]
    assert "CUDA-enabled PyTorch" in response.json()["detail"]


def test_process_group_termination_stops_child_processes() -> None:
    import asyncio
    import os
    import signal
    import sys

    async def scenario() -> None:
        child_code = "import time; time.sleep(120)"
        parent_code = (
            "import subprocess,sys,time; "
            f"p=subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
            "print(p.pid,flush=True); time.sleep(120)"
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", parent_code,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        assert process.stdout is not None
        child_line = await asyncio.wait_for(process.stdout.readline(), timeout=5)
        child_pid = int(child_line.decode().strip())
        await worker._terminate_process_group(process, grace_seconds=1)
        assert process.returncode is not None
        # The child may briefly remain as a zombie until init reaps it; it must no longer execute.
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            return
        stat_path = Path(f"/proc/{child_pid}/stat")
        if stat_path.exists():
            state = stat_path.read_text(encoding="utf-8").split()[2]
            assert state == "Z", "child process survived process-group termination"

    asyncio.run(scenario())


def test_bs_roformer_accepts_source_prefixed_vocal_and_instrumental_stems(tmp_path, monkeypatch) -> None:
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    source = job_dir / "source.wav"
    vocals = job_dir / "source_(Vocals).wav"
    instrumental = job_dir / "source_(Instrumental).wav"
    source.write_bytes(b"original-source")
    vocals.write_bytes(b"vocal-stem" * 1024)
    instrumental.write_bytes(b"instrumental-stem" * 1024)

    def fake_probe(command, **kwargs):
        return True, '{"format":{"duration":"20.0"}}'

    monkeypatch.setattr(worker, "_run_probe", fake_probe)
    outputs = worker._collect_verified_stem_outputs(
        job_dir, source, 20.0, 2, "two_stem", worker.SEPARATOR_MODEL,
    )
    assert {item["stem_type"] for item in outputs} == {"vocals", "instrumental"}
    assert {item["filename"] for item in outputs} == {"source_(Vocals).wav", "source_(Instrumental).wav"}
    assert all(item["duration_sec"] == 20.0 for item in outputs)
    assert all(len(item["sha256"]) == 64 for item in outputs)


def test_bs_roformer_rejects_incomplete_or_mismatched_stems(tmp_path, monkeypatch) -> None:
    import pytest

    job_dir = tmp_path / "job"
    job_dir.mkdir()
    source = job_dir / "source.wav"
    source.write_bytes(b"original-source")
    (job_dir / "source_(Vocals).wav").write_bytes(b"vocal-stem" * 1024)
    (job_dir / "source_(Instrumental).wav").write_bytes(b"instrumental-stem" * 1024)

    def wrong_duration(command, **kwargs):
        path = command[-1]
        duration = "15.0" if "Instrumental" in path else "20.0"
        return True, '{"format":{"duration":"' + duration + '"}}'

    monkeypatch.setattr(worker, "_run_probe", wrong_duration)
    with pytest.raises(RuntimeError, match="duration within"):
        worker._collect_verified_stem_outputs(
            job_dir, source, 20.0, 2, "two_stem", worker.SEPARATOR_MODEL,
        )


def test_sha256_file_streams_large_files(tmp_path) -> None:
    path = tmp_path / "large-audio.bin"
    path.write_bytes(b"a" * (3 * 1024 * 1024 + 17))
    import hashlib
    assert worker._sha256_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()
