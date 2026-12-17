# app/nodes/audio_extractor.py
# Audio is read from PostgreSQL and decoded entirely in memory (no temp files).

import io
import json
import re
import shutil
import subprocess
import threading

import numpy as np

from app import runtime
from app.database import audio_repository

NAME = "Audio Extractor"
TARGET_SR = 16000
DEFAULT_MODEL = "small"
MODELS = ("tiny", "base", "small", "medium", "large", "turbo")
FFMPEG_TIMEOUT = 600
ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")

_cache = {}                       # at most ONE loaded model is kept
_load_lock = threading.Lock()
_infer_lock = threading.Lock()    # one transcription at a time per process


# ───────────────────────── reference resolution ─────────────────────────

def asset_id_from(value, depth=0):
    if value is None or depth > 6:
        return None
    if isinstance(value, str):
        s = value.strip()
        if s[:1] in ("{", "["):
            try:
                return asset_id_from(json.loads(s), depth + 1)
            except ValueError:
                return None
        return s if ASSET_ID_RE.match(s) else None
    if isinstance(value, dict):
        for key in ("audio_asset_id", "asset_id", "file_id", "id"):
            found = asset_id_from(value.get(key), depth + 1)
            if found:
                return found
        for key in ("audio_asset", "metadata"):
            found = asset_id_from(value.get(key), depth + 1)
            if found:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            found = asset_id_from(item, depth + 1)
            if found:
                return found
    return None


# ───────────────────────── decoding (in memory) ─────────────────────────

def _decode_soundfile(data: bytes):
    import soundfile as sf
    chunks = []
    with sf.SoundFile(io.BytesIO(data)) as f:
        sr = f.samplerate
        while True:
            block = f.read(65536, dtype="float32", always_2d=True)
            if len(block) == 0:
                break
            chunks.append(block.mean(axis=1))
    if not chunks:
        raise ValueError("empty")
    audio = np.concatenate(chunks)
    if sr != TARGET_SR:
        new_len = int(len(audio) * TARGET_SR / sr)
        audio = np.interp(np.linspace(0, len(audio) - 1, new_len), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def _decode_ffmpeg(data: bytes):
    exe = shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:  # noqa: BLE001
            exe = None
    if not exe:
        raise ValueError("This format needs FFmpeg: run 'pip install imageio-ffmpeg' or install FFmpeg on the server.")
    try:
        proc = subprocess.run(
            [exe, "-nostdin", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(TARGET_SR), "pipe:1"],
            input=data, capture_output=True, timeout=FFMPEG_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("Audio decoding timed out.")
    if proc.returncode != 0 or not proc.stdout:
        raise ValueError("Could not decode this audio file (corrupted or unsupported).")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def decode_audio(data: bytes):
    try:
        audio = _decode_soundfile(data)
    except Exception:  # noqa: BLE001  (unsupported by libsndfile -> FFmpeg via pipes)
        audio = _decode_ffmpeg(data)
    if audio.size == 0:
        raise ValueError("The audio contains no samples.")
    return audio


# ───────────────────────── whisper ─────────────────────────

def _valid_models():
    try:
        import whisper
        return tuple(whisper.available_models())
    except Exception:  # noqa: BLE001
        return MODELS


def _get_model(name):
    try:
        import torch
        import whisper
    except ImportError:
        raise ValueError("Whisper is not installed on the server (pip install openai-whisper).")
    with _load_lock:
        if name not in _cache:
            _cache.clear()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            device = "cuda" if torch.cuda.is_available() else "cpu"
            try:
                _cache[name] = (whisper.load_model(name, device=device), device)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"could not load Whisper model '{name}': {type(exc).__name__}: {str(exc)[:150]}")
        return _cache[name]


def _language_name(code):
    try:
        from whisper.tokenizer import LANGUAGES
        return LANGUAGES.get(code, code).title()
    except Exception:  # noqa: BLE001
        return code


# ───────────────────────── node ─────────────────────────

def audio_extractor_node(state, config):
    cfg = config or {}

    model_name = str(cfg.get("model") or DEFAULT_MODEL).strip().lower()
    if model_name not in _valid_models():
        raise ValueError(f"{NAME}: unsupported Whisper model '{model_name}'.")

    mode = str(cfg.get("config_mode") or "").strip().lower()
    static_id = asset_id_from(cfg.get("audio_asset"))
    runtime_id = (
        asset_id_from(state.get("current_value"))                       # mapped / connected value wins
        or asset_id_from(state.get("audio_asset_id"))                   # Start node audio (auto)
        or asset_id_from(state.get("audio_assets"))
        or asset_id_from((state.get("data") or {}).get("start_audio_assets"))
    )

    if mode == "static":
        asset_id = static_id
        if not asset_id:
            raise ValueError(f"{NAME}: upload an audio file in Static mode.")
    elif mode == "dynamic":
        asset_id = runtime_id
        if not asset_id:
            raise ValueError(f"{NAME}: no audio asset reference resolved in Dynamic mode (map a variable or connect a node).")
    else:
        asset_id = runtime_id or static_id
        if not asset_id:
            raise ValueError(f"{NAME}: no audio provided (upload a file, map a variable, or connect a node).")

    try:
        found = runtime.run_async(audio_repository.get_audio(asset_id), timeout=120)
    except Exception:  # noqa: BLE001
        raise ValueError(f"{NAME}: could not read the audio from the database.")
    if not found:
        raise ValueError(f"{NAME}: audio asset not found (it may have been deleted).")
    meta, data = found

    try:
        audio = decode_audio(data)
    except ValueError as exc:
        raise ValueError(f"{NAME}: {exc}")
    del data

    try:
        model, device = _get_model(model_name)
    except ValueError as exc:
        raise ValueError(f"{NAME}: {exc}")

    try:
        with _infer_lock:
            result = model.transcribe(audio, task="transcribe", fp16=(device == "cuda"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{NAME}: transcription failed ({type(exc).__name__}: {str(exc)[:150]}).")

    text = (result.get("text") or "").strip()
    if not text:
        raise ValueError(f"{NAME}: no speech was detected in the audio.")
    code = result.get("language") or "und"

    out = {
        "audio_asset_id": asset_id,
        "filename": meta["filename"],
        "original_format": meta["file_extension"],
        "model": model_name,
        "device": device,
        "duration_seconds": round(len(audio) / TARGET_SR, 2),
        "transcription": {
            "text": text,
            "language": {"name": _language_name(code), "code": code},
        },
        "status": "success",
    }
    return {
        "current_value": out,
        "data": {**(state.get("data") or {}), "audio_extractor": out},
    }