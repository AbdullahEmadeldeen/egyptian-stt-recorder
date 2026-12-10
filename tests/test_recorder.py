"""Tests for prompt selection, 16 kHz mono PCM normalization, and local storage."""

from __future__ import annotations

import csv
import io
import random
import sys
import tempfile
import unittest
import wave
from collections import Counter
from pathlib import Path

import numpy as np

RECORDER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECORDER_DIR))

from audio_utils import (  # noqa: E402
    TARGET_SAMPLE_RATE,
    decode_base64_wav,
    encode_pcm16_wav,
    normalize_wav_bytes,
)
from drive_storage import CSV_FIELDNAMES, LocalRecordingStorage  # noqa: E402
from prompts import PromptItem, load_prompts, select_next_prompt  # noqa: E402


class AudioUtilsTests(unittest.TestCase):
    def test_resamples_stereo_48k_to_mono_16k_pcm16(self) -> None:
        src_rate = 48000
        duration = 1.0
        t = np.linspace(0, duration, int(src_rate * duration), endpoint=False)
        tone = 0.25 * np.sin(2 * np.pi * 440.0 * t)
        stereo = np.stack([tone, tone], axis=1)
        pcm16 = (stereo * 32767.0).astype("<i2")

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(src_rate)
            wf.writeframes(pcm16.tobytes())

        processed = normalize_wav_bytes(buf.getvalue())
        self.assertEqual(processed.sample_rate_hz, TARGET_SAMPLE_RATE)
        self.assertAlmostEqual(processed.duration_sec, 1.0, places=2)
        self.assertFalse(processed.is_too_short)
        self.assertFalse(processed.is_too_quiet)
        self.assertFalse(processed.is_clipped)

        with wave.open(io.BytesIO(processed.wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)

    def test_detects_silence_and_short_clip(self) -> None:
        quiet = np.zeros(int(0.2 * TARGET_SAMPLE_RATE), dtype=np.float32)
        raw = encode_pcm16_wav(quiet, TARGET_SAMPLE_RATE)
        processed = normalize_wav_bytes(raw)
        self.assertTrue(processed.is_too_short)
        self.assertTrue(processed.is_too_quiet)

    def test_decode_data_url_wav(self) -> None:
        import base64

        t = np.linspace(0, 0.8, int(0.8 * TARGET_SAMPLE_RATE), endpoint=False)
        raw = encode_pcm16_wav(0.2 * np.sin(2 * np.pi * 300.0 * t), TARGET_SAMPLE_RATE)
        data_url = "data:audio/wav;base64," + base64.b64encode(raw).decode("ascii")
        processed = decode_base64_wav(data_url)
        self.assertFalse(processed.is_too_short)
        self.assertFalse(processed.is_too_quiet)


class PromptSelectionTests(unittest.TestCase):
    def test_load_bundled_prompts(self) -> None:
        items = load_prompts(RECORDER_DIR / "prompts.csv")
        self.assertGreaterEqual(len(items), 300)

    def test_balanced_random_prioritizes_least_recorded_and_avoids_session_repeats(self) -> None:
        prompts = [
            PromptItem("p1", "شغل النور", "f", "complete"),
            PromptItem("p2", "اطفي المروحة", "f", "complete"),
            PromptItem("p3", "افتح التكييف", "f", "complete"),
        ]
        counts = Counter({"p1": 4, "p2": 1, "p3": 0})
        picked = select_next_prompt(prompts, counts, session_seen_ids=set(), mode="balanced_random", rng=random.Random(1))
        self.assertEqual(picked.prompt_id, "p3")

        picked_next = select_next_prompt(
            prompts, counts, session_seen_ids={"p3"}, mode="balanced_random", rng=random.Random(1)
        )
        self.assertEqual(picked_next.prompt_id, "p2")


class LocalStorageTests(unittest.TestCase):
    def test_saves_wav_and_appends_anonymous_csv_with_age_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            storage = LocalRecordingStorage(Path(tmpdir))
            wav_bytes = encode_pcm16_wav(np.full(8000, 0.1, dtype=np.float32), TARGET_SAMPLE_RATE)
            saved = storage.save_recording(
                wav_bytes=wav_bytes,
                prompt_id="p_123",
                sentence="شغل نور الصالة",
                category="complete",
                age_group="30",
                duration_sec=0.5,
                sample_rate_hz=16000,
            )

            self.assertTrue(saved.audio_filename.endswith(".wav"))
            self.assertIn("_age30_", saved.recording_id)
            self.assertEqual(saved.age_group, "30")
            self.assertIn(saved.recording_id, saved.audio_filename)
            self.assertTrue((Path(tmpdir) / "audio" / saved.audio_filename).exists())

            with (Path(tmpdir) / "recordings.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(list(rows[0].keys()), CSV_FIELDNAMES)
            self.assertEqual(rows[0]["age_group"], "30")
            self.assertEqual(rows[0]["sentence"], "شغل نور الصالة")
            self.assertEqual(rows[0]["audio_filename"], saved.audio_filename)
            self.assertEqual(storage.get_recorded_counts()["p_123"], 1)


if __name__ == "__main__":
    unittest.main()
