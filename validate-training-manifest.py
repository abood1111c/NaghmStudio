#!/usr/bin/env python3
"""Validate ownership/consent and basic audio integrity before dataset preprocessing.

This writes metadata only. It does NOT create model tensors, train weights, or certify
that a model has learned a dialect. Model-specific preprocessing is a separate step.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import shutil
import tempfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".wav", ".flac", ".mp3", ".ogg", ".opus"}
REQUIRED_FIELDS = {
    "filename", "transcript", "language", "dialect", "contains_voice",
    "speaker_consent", "rights_holder_permission", "license_reference", "training_permission", "caption",
}
YES = {"yes", "true", "1", "approved", "granted"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_audio(path: Path) -> tuple[float, int, int]:
    command = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels:format=duration",
        "-of", "json", str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise ValueError(f"FFprobe could not decode {path.name}: {result.stderr[-500:]}")
    payload = json.loads(result.stdout)
    streams = payload.get("streams") or []
    if not streams:
        raise ValueError(f"No audio stream was found in {path.name}.")
    duration = float(payload.get("format", {}).get("duration") or 0)
    rate = int(streams[0].get("sample_rate") or 0)
    channels = int(streams[0].get("channels") or 0)
    if not 2.0 <= duration <= 600.0:
        raise ValueError(f"{path.name}: duration must be between 2 and 600 seconds; got {duration:.2f}.")
    if rate < 16000 or channels not in (1, 2):
        raise ValueError(f"{path.name}: expected sample rate >=16 kHz and mono/stereo audio.")
    return duration, rate, channels


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio-root", required=True, type=Path)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="Audit JSONL output")
    parser.add_argument("--ace-output-dir", type=Path, help="Optional ACE-Step annotated audio dataset output directory")
    args = parser.parse_args()

    root = args.audio_root.resolve()
    manifest = args.csv.resolve()
    if not root.is_dir() or not manifest.is_file():
        print("Audio root or CSV manifest does not exist.", file=sys.stderr)
        return 2

    accepted: list[dict[str, object]] = []
    seen_hashes: set[str] = set()
    errors: list[str] = []
    with manifest.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = set(reader.fieldnames or [])
        missing = REQUIRED_FIELDS - fields
        if missing:
            print("CSV is missing required columns: " + ", ".join(sorted(missing)), file=sys.stderr)
            return 2

        for line_number, raw in enumerate(reader, start=2):
            try:
                filename = (raw.get("filename") or "").strip()
                candidate = (root / filename).resolve()
                candidate.relative_to(root)
                if not candidate.is_file() or candidate.suffix.lower() not in ALLOWED_EXTENSIONS:
                    raise ValueError("audio file is missing or has an unsupported extension")

                transcript = (raw.get("transcript") or "").strip()
                caption = (raw.get("caption") or "").strip()
                language = (raw.get("language") or "").strip()
                dialect = (raw.get("dialect") or "").strip()
                instruments = (raw.get("instruments") or "").strip()
                rhythm = (raw.get("rhythm") or "").strip()
                maqam = (raw.get("maqam") or "").strip()
                bpm_raw = (raw.get("bpm") or "").strip()
                keyscale = (raw.get("keyscale") or "").strip()
                timesignature = (raw.get("timesignature") or "").strip()
                license_reference = (raw.get("license_reference") or "").strip()
                permission = (raw.get("training_permission") or "").strip().lower()
                owner_permission = (raw.get("rights_holder_permission") or "").strip().lower()
                has_voice = (raw.get("contains_voice") or "").strip().lower() in YES
                speaker_permission = (raw.get("speaker_consent") or "").strip().lower()

                if not caption:
                    raise ValueError("a descriptive caption is required for each training track")
                if not transcript and has_voice:
                    raise ValueError("a singing/vocal recording needs an accurate transcript")
                if not language or not dialect:
                    raise ValueError("language and dialect must be specified")
                if permission not in YES or owner_permission not in YES or not license_reference:
                    raise ValueError("explicit training permission, rights-holder permission and a traceable license reference are required")
                if has_voice and speaker_permission not in YES:
                    raise ValueError("speaker consent is required for voice-containing recordings")

                if bpm_raw:
                    bpm_value = float(bpm_raw)
                    if not 30 <= bpm_value <= 300:
                        raise ValueError("BPM must be between 30 and 300")
                else:
                    bpm_value = None
                if timesignature and not re.fullmatch(r"\d{1,2}(/\d{1,2})?", timesignature):
                    raise ValueError("time signature must be a number such as 4 or a fraction such as 7/8")
                duration, sample_rate, channels = probe_audio(candidate)
                digest = sha256_file(candidate)
                if digest in seen_hashes:
                    raise ValueError("duplicate audio content (SHA-256 matches an earlier row)")
                seen_hashes.add(digest)
                accepted.append({
                    "audio_path": str(candidate), "filename": filename, "transcript": transcript, "caption": caption,
                    "language": language, "dialect": dialect, "contains_voice": has_voice,
                    "instruments": instruments, "rhythm": rhythm, "maqam": maqam, "bpm": bpm_value,
                    "keyscale": keyscale, "timesignature": timesignature,
                    "duration_sec": round(duration, 3), "sample_rate": sample_rate,
                    "channels": channels, "sha256": digest,
                    "license_reference": license_reference,
                    "speaker_consent": has_voice,
                    "rights_holder_permission": True, "training_permission": True,
                })
            except Exception as exc:  # report each row without silently accepting it
                errors.append(f"line {line_number}: {exc}")

    if errors:
        print("Manifest validation failed; no output manifest was written:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    if not accepted:
        print("Manifest has no approved audio rows; nothing to validate.", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as output:
        for row in accepted:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")

    if args.ace_output_dir:
        target = args.ace_output_dir.resolve()
        if target.exists() and any(target.iterdir()):
            print(f"ACE-Step output directory must be new or empty: {target}", file=sys.stderr)
            return 2
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.staging-", dir=target.parent))
        try:
            ace_samples: list[dict[str, object]] = []
            for index, row in enumerate(accepted, start=1):
                source = Path(str(row["audio_path"]))
                safe_stem = f"track-{index:05d}-{str(row['sha256'])[:10]}"
                audio_target = staging / f"{safe_stem}{source.suffix.lower()}"
                shutil.copy2(source, audio_target)

                is_instrumental = not bool(row["contains_voice"])
                lyrics = str(row["transcript"]).strip() if not is_instrumental else "[Instrumental]"
                (staging / f"{safe_stem}.lyrics.txt").write_text(lyrics, encoding="utf-8")

                # Put all language/style annotations into the actual caption that the
                # Training V2 text encoder receives. Unknown JSON keys are metadata
                # only; they are NOT guaranteed to become learning signals.
                caption_parts = [
                    str(row["caption"]),
                    f"Language: {row['language']}",
                    f"Dialect: {row['dialect']}",
                ]
                if row.get("instruments"):
                    caption_parts.append(f"Instruments: {row['instruments']}")
                if row.get("rhythm"):
                    caption_parts.append(f"Rhythm: {row['rhythm']}")
                if row.get("maqam"):
                    caption_parts.append(f"Maqam: {row['maqam']}")
                caption = "; ".join(part for part in caption_parts if part)
                (staging / f"{safe_stem}.caption.txt").write_text(caption, encoding="utf-8")

                annotation = {
                    "id": safe_stem,
                    "filename": audio_target.name,
                    "audio_path": audio_target.name,
                    "caption": caption,
                    "genre": "",
                    "lyrics": lyrics,
                    "raw_lyrics": str(row["transcript"]).strip(),
                    "formatted_lyrics": lyrics,
                    "language": str(row["language"]),
                    "dialect": str(row["dialect"]),
                    "is_instrumental": is_instrumental,
                    "bpm": row.get("bpm"),
                    "keyscale": row.get("keyscale") or None,
                    "timesignature": row.get("timesignature") or None,
                    "duration": round(float(row["duration_sec"]), 3),
                    "custom_tag": "",
                    "labeled": True,
                    "prompt_override": "caption",
                    "source_sha256": row["sha256"],
                    "license_reference": row["license_reference"],
                }
                ace_samples.append(annotation)
                (staging / f"{safe_stem}.json").write_text(
                    json.dumps(annotation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )

            # Side-Step / ACE-Step Training V2 requires an explicit dataset JSON
            # when captions and lyrics must reach its preprocessing/text-encoding
            # stages. Merely putting sidecars beside audio is not enough for this CLI.
            dataset_payload = {
                "metadata": {
                    "name": target.name,
                    "num_samples": len(ace_samples),
                    "all_instrumental": all(bool(item["is_instrumental"]) for item in ace_samples),
                    "genre_ratio": 0,
                    "tag_position": "prepend",
                    "custom_tag": "",
                },
                "samples": ace_samples,
            }
            (staging / "dataset.json").write_text(
                json.dumps(dataset_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )

            # Verify every referenced audio file and required learning field before
            # publishing the staged dataset directory.
            for sample in ace_samples:
                audio_ref = (staging / str(sample["audio_path"])).resolve()
                audio_ref.relative_to(staging.resolve())
                if not audio_ref.is_file() or not str(sample["caption"]).strip() or not str(sample["lyrics"]).strip():
                    raise ValueError(f"ACE-Step dataset JSON contains an incomplete sample: {sample['id']}")
            if target.exists():
                target.rmdir()
            staging.replace(target)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    total_seconds = sum(float(row["duration_sec"]) for row in accepted)
    print(f"Validated {len(accepted)} licensed recordings ({total_seconds / 3600:.2f} hours).")
    print(f"Metadata manifest: {args.output.resolve()}")
    if args.ace_output_dir:
        print(f"ACE-Step annotated audio dataset: {args.ace_output_dir.resolve()}")
        print("The dataset includes dataset.json for ACE-Step Training V2; captions, lyrics and supported musical metadata are mapped to its documented sample fields.")
        print("The dataset is now ready for official ACE-Step tensor preprocessing; no model weights have been trained yet.")
    else:
        print("This is consent/metadata validation only; model-specific preprocessing and a real training run are still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
