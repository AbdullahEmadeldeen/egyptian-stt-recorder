"""Anonymous Egyptian Arabic Voice Recorder connected to Google Drive."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import streamlit as st

from audio_utils import ProcessedAudio, decode_base64_wav, normalize_wav_bytes
from drive_storage import AGE_GROUPS, GoogleDriveStorage, LocalRecordingStorage, StorageBackend
from prompts import PromptItem, load_prompts, select_next_prompt
from timed_recorder import timed_recorder

APP_DIR = Path(__file__).resolve().parent


@st.cache_data
def get_prompts() -> list[PromptItem]:
    return load_prompts()


@st.cache_resource
def get_storage() -> tuple[StorageBackend, str | None]:
    """Connect to Google Drive if configured in st.secrets; otherwise local fallback."""
    try:
        has_gdrive = "gdrive" in st.secrets
    except Exception:
        has_gdrive = False

    if has_gdrive:
        try:
            backend = GoogleDriveStorage(st.secrets["gdrive"])
            return backend, None
        except Exception as exc:  # pragma: no cover - runtime credential check
            local = LocalRecordingStorage(APP_DIR / "local_recordings")
            return local, f"Google Drive connection failed ({exc}); saving locally instead."

    return (
        LocalRecordingStorage(APP_DIR / "local_recordings"),
        "Google Drive secrets not configured yet; saving locally in recorder/local_recordings/.",
    )


def _refresh_counts(storage: StorageBackend) -> Counter[str]:
    if "recorded_counts" not in st.session_state:
        try:
            st.session_state.recorded_counts = storage.get_recorded_counts()
        except Exception:
            st.session_state.recorded_counts = Counter()
    return st.session_state.recorded_counts


def _pick_new_prompt(prompts: list[PromptItem], counts: Counter[str], mode: str) -> None:
    seen: set[str] = st.session_state.setdefault("seen_prompt_ids", set())
    if len(seen) >= len(prompts):
        seen.clear()
    chosen = select_next_prompt(prompts, counts, session_seen_ids=seen, mode=mode)
    seen.add(chosen.prompt_id)
    st.session_state.current_prompt = chosen
    st.session_state.last_processed_capture_id = None
    st.session_state.pending_audio = None


def _save_and_advance(
    storage: StorageBackend,
    pending: ProcessedAudio,
    prompt: PromptItem,
    age_group: str,
    counts: Counter[str],
    prompts: list[PromptItem],
    sampling_mode: str,
) -> None:
    with st.spinner("Saving recording..."):
        saved = storage.save_recording(
            wav_bytes=pending.wav_bytes,
            prompt_id=prompt.prompt_id,
            sentence=prompt.prompt_text,
            category=prompt.category,
            age_group=age_group,
            duration_sec=pending.duration_sec,
            sample_rate_hz=pending.sample_rate_hz,
        )
    counts[prompt.prompt_id] += 1
    st.session_state.session_saved_count = st.session_state.get("session_saved_count", 0) + 1
    st.session_state.last_saved_msg = (
        f"Saved `{saved.audio_filename}` ({pending.duration_sec:.1f}s) to {saved.storage_mode}."
    )
    _pick_new_prompt(prompts, counts, sampling_mode)
    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Egyptian Arabic Voice Recorder",
        page_icon="🎙️",
        layout="centered",
    )

    st.markdown(
        """
        <style>
        .prompt-card {
            direction: rtl;
            text-align: center;
            padding: 28px 20px;
            margin: 12px 0 18px 0;
            border-radius: 16px;
            border: 1px solid rgba(148, 163, 184, 0.35);
            background: rgba(241, 245, 249, 0.75);
            font-size: 2rem;
            font-weight: 700;
            line-height: 1.55;
            color: #0f172a;
        }
        @media (prefers-color-scheme: dark) {
            .prompt-card {
                background: rgba(30, 41, 59, 0.75);
                color: #f8fafc;
            }
        }
        .privacy-note {
            font-size: 0.88rem;
            opacity: 0.8;
            text-align: center;
            margin-bottom: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title("🎙️ Anonymous Egyptian Voice Recorder")
    st.markdown(
        '<div class="privacy-note">'
        "No sign-in and no personal data collected — only the audio clip, timestamp, age group tag, and random ID are saved."
        "</div>",
        unsafe_allow_html=True,
    )

    prompts = get_prompts()
    storage, storage_notice = get_storage()
    counts = _refresh_counts(storage)

    selected_age_group: str | None = st.radio(
        "Age group (anonymous — stored in the clip ID for dataset analysis)",
        options=list(AGE_GROUPS.keys()),
        index=None,
        horizontal=True,
        key="selected_age_group",
    )

    with st.sidebar:
        st.header("Recording Settings")
        duration_sec = st.select_slider(
            "Auto-stop duration (seconds)",
            options=[3.0, 3.5, 4.0],
            value=4.0,
        )
        sampling_mode = st.radio(
            "Sentence selection",
            options=["balanced_random", "pure_random"],
            format_func=lambda m: (
                "Balanced Random (prioritizes unrecorded)"
                if m == "balanced_random"
                else "Pure Random"
            ),
            index=0,
        )
        auto_save = st.checkbox(
            "Auto-save & advance after recording",
            value=False,
            help="When enabled, valid clips upload automatically and jump to the next sentence.",
        )
        use_fallback_mic = st.checkbox(
            "Use manual Start/Stop mic fallback",
            value=False,
            help="Enable if your browser blocks the timed recorder microphone permission.",
        )

        st.divider()
        session_saved = st.session_state.get("session_saved_count", 0)
        covered_prompts = sum(1 for p in prompts if counts.get(p.prompt_id, 0) > 0)
        st.metric("Saved in this session", session_saved)
        st.metric("Sentences covered", f"{covered_prompts} / {len(prompts)}")
        st.caption(f"Storage mode: `{storage.mode_name}`")
        if storage_notice:
            st.info(storage_notice)

    if "current_prompt" not in st.session_state:
        _pick_new_prompt(prompts, counts, sampling_mode)

    prompt: PromptItem = st.session_state.current_prompt

    st.markdown(
        f'<div class="prompt-card" lang="ar" dir="rtl">{prompt.prompt_text}</div>',
        unsafe_allow_html=True,
    )

    col_skip, col_info = st.columns([1, 2])
    with col_skip:
        if st.button("🔀 Skip / New Sentence", use_container_width=True):
            _pick_new_prompt(prompts, counts, sampling_mode)
            st.rerun()
    with col_info:
        existing_n = counts.get(prompt.prompt_id, 0)
        st.caption(
            f"Prompt ID: `{prompt.prompt_id}` · Category: `{prompt.category}` · Existing takes: **{existing_n}**"
        )

    if st.session_state.get("last_saved_msg"):
        st.success(st.session_state.pop("last_saved_msg"))

    if selected_age_group is None:
        st.info("👆 Select your age group above to enable recording (stays selected for your session).")
        return

    # Capture audio either via timed auto-stop component or standard manual mic input.
    if not use_fallback_mic:
        capture = timed_recorder(
            prompt_id=prompt.prompt_id,
            duration_sec=duration_sec,
            key=f"rec_{prompt.prompt_id}",
        )
        if isinstance(capture, dict) and capture.get("wav_b64"):
            capture_id = capture.get("capture_id")
            if capture_id != st.session_state.get("last_processed_capture_id"):
                st.session_state.last_processed_capture_id = capture_id
                try:
                    processed = decode_base64_wav(capture["wav_b64"])
                    st.session_state.pending_audio = processed
                except Exception as exc:
                    st.error(f"Could not decode recording: {exc}")
                    st.session_state.pending_audio = None
    else:
        uploaded_mic = st.audio_input(
            "Record the sentence manually, then click Stop",
            key=f"fallback_mic_{prompt.prompt_id}",
        )
        if uploaded_mic is not None:
            raw_bytes = uploaded_mic.getvalue()
            capture_id = f"fb_{prompt.prompt_id}_{len(raw_bytes)}"
            if capture_id != st.session_state.get("last_processed_capture_id"):
                st.session_state.last_processed_capture_id = capture_id
                try:
                    st.session_state.pending_audio = normalize_wav_bytes(raw_bytes)
                except Exception as exc:
                    st.error(f"Could not read audio: {exc}")
                    st.session_state.pending_audio = None

    pending = st.session_state.get("pending_audio")
    if pending is not None:
        if pending.is_too_short:
            st.warning(f"Recording is very short ({pending.duration_sec:.2f}s). Please record again.")
        elif pending.is_too_quiet:
            st.warning("Recording looks almost silent — check your microphone or speak closer.")
        elif pending.is_clipped:
            st.warning("Audio clipped slightly; consider speaking slightly softer or farther from the mic.")

        is_valid = not pending.is_too_short and not pending.is_too_quiet

        if auto_save and is_valid:
            _save_and_advance(
                storage, pending, prompt, selected_age_group, counts, prompts, sampling_mode
            )

        st.audio(pending.wav_bytes, format="audio/wav")
        st.caption(
            f"Format: 16,000 Hz · Mono · 16-bit PCM WAV · Duration: {pending.duration_sec:.2f}s · Age tag: `age{AGE_GROUPS[selected_age_group]}`"
        )

        save_col, discard_col = st.columns([2, 1])
        with save_col:
            if st.button("✅ Save & Next Sentence", type="primary", use_container_width=True):
                if pending.is_too_short:
                    st.error("Clip is too short to save. Please re-record.")
                else:
                    _save_and_advance(
                        storage, pending, prompt, selected_age_group, counts, prompts, sampling_mode
                    )
        with discard_col:
            if st.button("🗑️ Discard", use_container_width=True):
                st.session_state.pending_audio = None
                st.rerun()


if __name__ == "__main__":
    main()
