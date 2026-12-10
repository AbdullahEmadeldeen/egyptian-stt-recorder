"""Audio validation and conversion to 16 kHz, mono, 16-bit signed PCM WAV."""

from __future__ import annotations

import base64
import io
import wave
from dataclasses import dataclass

import numpy as np

TARGET_SAMPLE_RATE = 16000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH_BYTES = 2
MIN_DURATION_SEC = 0.4
SILENCE_RMS_THRESHOLD = 0.004
CLIPPING_PEAK_THRESHOLD = 0.99


@dataclass(frozen=True)
class ProcessedAudio:
    """Validated 16 kHz mono 16-bit PCM WAV payload and quality metrics."""

    wav_bytes: bytes
    duration_sec: float
    sample_rate_hz: int
    rms_level: float
    peak_level: float
    is_too_short: bool
    is_too_quiet: bool
    is_clipped: bool


def _linear_resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Resample 1D float32 audio cleanly without external C dependencies."""
    if src_rate == dst_rate or len(samples) == 0:
        return samples.astype(np.float32, copy=False)
    dst_len = max(1, int(round(len(samples) * dst_rate / src_rate)))
    src_positions = np.linspace(0.0, len(samples) - 1, num=dst_len, dtype=np.float64)
    idx_positions = np.arange(len(samples), dtype=np.float64)
    return np.interp(src_positions, idx_positions, samples).astype(np.float32)


def _decode_wav_to_mono_float(raw_wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Read PCM WAV bytes (8/16/32-bit int) into normalized [-1, 1] mono float32."""
    with wave.open(io.BytesIO(raw_wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        frames = wf.readframes(n_frames)

    if sample_rate <= 0 or channels <= 0:
        raise ValueError("Invalid WAV header metadata.")

    if sampwidth == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif sampwidth == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth * 8}-bit")

    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)

    return data.astype(np.float32, copy=False), sample_rate


def encode_pcm16_wav(samples: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> bytes:
    """Encode 1D [-1, 1] float32 samples into 16-bit signed mono PCM WAV bytes."""
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(TARGET_CHANNELS)
        wf.setsampwidth(TARGET_SAMPLE_WIDTH_BYTES)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def normalize_wav_bytes(raw_wav_bytes: bytes) -> ProcessedAudio:
    """Convert incoming WAV bytes to 16 kHz mono 16-bit PCM and compute quality flags."""
    mono_samples, src_rate = _decode_wav_to_mono_float(raw_wav_bytes)
    if len(mono_samples) == 0:
        empty_wav = encode_pcm16_wav(np.zeros(0, dtype=np.float32), TARGET_SAMPLE_RATE)
        return ProcessedAudio(
            wav_bytes=empty_wav,
            duration_sec=0.0,
            sample_rate_hz=TARGET_SAMPLE_RATE,
            rms_level=0.0,
            peak_level=0.0,
            is_too_short=True,
            is_too_quiet=True,
            is_clipped=False,
        )

    # Remove DC offset from cheap mics before measuring RMS / encoding.
    mono_samples = mono_samples - float(np.mean(mono_samples))
    resampled = _linear_resample(mono_samples, src_rate, TARGET_SAMPLE_RATE)
    duration_sec = len(resampled) / float(TARGET_SAMPLE_RATE)
    rms_level = float(np.sqrt(np.mean(np.square(resampled)))) if len(resampled) else 0.0
    peak_level = float(np.max(np.abs(resampled))) if len(resampled) else 0.0

    wav_bytes = encode_pcm16_wav(resampled, TARGET_SAMPLE_RATE)
    return ProcessedAudio(
        wav_bytes=wav_bytes,
        duration_sec=round(duration_sec, 3),
        sample_rate_hz=TARGET_SAMPLE_RATE,
        rms_level=round(rms_level, 5),
        peak_level=round(peak_level, 5),
        is_too_short=duration_sec < MIN_DURATION_SEC,
        is_too_quiet=rms_level < SILENCE_RMS_THRESHOLD,
        is_clipped=peak_level >= CLIPPING_PEAK_THRESHOLD,
    )


def decode_base64_wav(b64_payload: str) -> ProcessedAudio:
    """Decode base64 WAV payload (with or without data URL prefix) and normalize."""
    if "," in b64_payload and b64_payload.strip().startswith("data:"):
        b64_payload = b64_payload.split(",", 1)[1]
    raw_bytes = base64.b64decode(b64_payload)
    return normalize_wav_bytes(raw_bytes)
