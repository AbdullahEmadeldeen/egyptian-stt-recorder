"""مسجل الصوت المصري المجهول — متوافق مع الهاتف والكمبيوتر ومرتبط بجوجل درايف."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import streamlit as st

from audio_utils import ProcessedAudio, normalize_wav_bytes
from drive_storage import AGE_GROUPS, GoogleDriveStorage, LocalRecordingStorage, StorageBackend
from prompts import PromptItem, load_prompts, select_next_prompt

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
            return local, f"تعذر الاتصال بجوجل درايف ({exc})؛ يتم الحفظ محلياً مؤقتاً."

    return (
        LocalRecordingStorage(APP_DIR / "local_recordings"),
        "إعدادات جوجل درايف غير مضافة بعد؛ يتم الحفظ محلياً في local_recordings/.",
    )


def _refresh_counts(storage: StorageBackend) -> Counter[str]:
    if "recorded_counts" not in st.session_state:
        try:
            st.session_state.recorded_counts = storage.get_recorded_counts()
        except Exception:
            st.session_state.recorded_counts = Counter()
    return st.session_state.recorded_counts


def _pick_new_prompt(prompts: list[PromptItem], counts: Counter[str]) -> None:
    seen: set[str] = st.session_state.setdefault("seen_prompt_ids", set())
    if len(seen) >= len(prompts):
        seen.clear()
    chosen = select_next_prompt(prompts, counts, session_seen_ids=seen, mode="balanced_random")
    seen.add(chosen.prompt_id)
    st.session_state.current_prompt = chosen
    st.session_state.rec_nonce = st.session_state.get("rec_nonce", 0) + 1


def _save_and_advance(
    storage: StorageBackend,
    pending: ProcessedAudio,
    prompt: PromptItem,
    age_group: str,
    counts: Counter[str],
    prompts: list[PromptItem],
) -> None:
    with st.spinner("جاري رفع وحفظ التسجيل..."):
        storage.save_recording(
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
    st.session_state.last_saved_msg = "✅ تم حفظ التسجيل بنجاح! شكراً لمشاركتك."
    _pick_new_prompt(prompts, counts)
    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="مسجل الصوت المصري",
        page_icon="🎙️",
        layout="centered",
        initial_sidebar_state="collapsed",
    )

    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 0.75rem !important;
            padding-bottom: 1.25rem !important;
            max-width: 640px;
        }
        h1, .privacy-note,
        div[data-testid="stMarkdownContainer"],
        div[data-testid="stAlert"],
        div[data-testid="stButtonGroup"],
        div[data-testid="stCaptionContainer"],
        div[data-testid="stAudioInput"] > label {
            direction: rtl;
            text-align: right;
        }
        h1 {
            text-align: center !important;
            font-size: 1.5rem !important;
            margin: 0 0 0.15rem 0 !important;
            padding: 0 !important;
        }
        /* Keep audio waveform & playback timeline left-to-right on phones and Windows */
        div[data-testid="stAudioInput"] > div,
        audio {
            direction: ltr !important;
        }
        div[data-testid="stAudioInput"] > div {
            min-height: 76px !important;
            padding: 10px 14px !important;
            border: 2px solid rgba(239, 68, 68, 0.38) !important;
            border-radius: 16px !important;
            align-items: center !important;
        }
        button[data-testid="stAudioInputActionButton"] {
            width: 56px !important;
            height: 56px !important;
            min-width: 56px !important;
            min-height: 56px !important;
            border-radius: 999px !important;
            display: inline-flex !important;
            align-items: center !important;
            justify-content: center !important;
            transition: transform 0.1s ease, box-shadow 0.15s ease !important;
        }
        button[data-testid="stAudioInputActionButton"][aria-label="Record"] {
            background-color: #ef4444 !important;
            color: #ffffff !important;
            box-shadow: 0 4px 16px rgba(239, 68, 68, 0.42) !important;
        }
        button[data-testid="stAudioInputActionButton"][aria-label="Stop recording"] {
            background-color: #b91c1c !important;
            color: #ffffff !important;
            box-shadow: 0 0 0 6px rgba(239, 68, 68, 0.25) !important;
        }
        button[data-testid="stAudioInputActionButton"][aria-label="Play"],
        button[data-testid="stAudioInputActionButton"][aria-label="Pause"] {
            background-color: #2563eb !important;
            color: #ffffff !important;
            box-shadow: 0 4px 12px rgba(37, 99, 235, 0.32) !important;
        }
        button[data-testid="stAudioInputActionButton"] svg {
            width: 28px !important;
            height: 28px !important;
        }
        .privacy-note {
            font-size: 0.85rem;
            opacity: 0.82;
            text-align: center !important;
            margin-bottom: 0.5rem;
        }
        .prompt-card {
            direction: rtl;
            text-align: center;
            padding: 16px 14px;
            margin: 6px 0 8px 0;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.35);
            background: rgba(241, 245, 249, 0.8);
            font-size: 1.7rem;
            font-weight: 700;
            line-height: 1.5;
            color: #0f172a;
        }
        @media (max-width: 640px) {
            .prompt-card {
                font-size: 1.38rem;
                padding: 14px 10px;
            }
            h1 {
                font-size: 1.35rem !important;
            }
        }
        @media (prefers-color-scheme: dark) {
            .prompt-card {
                background: rgba(30, 41, 59, 0.8);
                color: #f8fafc;
            }
        }
        div[data-testid="stButton"] button {
            min-height: 44px;
            font-size: 0.98rem;
            font-weight: 600;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title("🎙️ مسجل الصوت المصري")
    st.markdown(
        '<div class="privacy-note">'
        "مجهول تماماً بدون تسجيل دخول — يحفظ الصوت والفئة العمرية فقط."
        "</div>",
        unsafe_allow_html=True,
    )

    prompts = get_prompts()
    storage, storage_notice = get_storage()
    counts = _refresh_counts(storage)

    selected_age_group: str | None = st.pills(
        "اختر الفئة العمرية:",
        options=list(AGE_GROUPS.keys()),
        selection_mode="single",
        default=None,
        width="stretch",
        key="selected_age_group",
    )

    with st.sidebar:
        st.header("إحصائيات المساهمة")
        session_saved = st.session_state.get("session_saved_count", 0)
        covered_prompts = sum(1 for p in prompts if counts.get(p.prompt_id, 0) > 0)
        st.metric("تسجيلاتك في هذه الجلسة", session_saved)
        st.metric("الجمل المسجلة", f"{covered_prompts} / {len(prompts)}")
        if storage_notice:
            st.info(storage_notice)

    if "current_prompt" not in st.session_state:
        _pick_new_prompt(prompts, counts)

    prompt: PromptItem = st.session_state.current_prompt
    rec_nonce: int = st.session_state.get("rec_nonce", 0)

    st.markdown(
        f'<div class="prompt-card" lang="ar" dir="rtl">{prompt.prompt_text}</div>',
        unsafe_allow_html=True,
    )

    col_skip, col_info = st.columns([1, 1])
    with col_skip:
        if st.button("🔀 جملة أخرى", use_container_width=True):
            _pick_new_prompt(prompts, counts)
            st.rerun()
    with col_info:
        existing_n = counts.get(prompt.prompt_id, 0)
        st.caption(f"التسجيلات السابقة للجملة: **{existing_n}**")

    if st.session_state.get("last_saved_msg"):
        st.success(st.session_state.pop("last_saved_msg"))

    if selected_age_group is None:
        st.info("👆 اختر الفئة العمرية بالأعلى أولاً لتفعيل التسجيل.")
        return

    audio_file = st.audio_input(
        "1️⃣ اضغط الميكروفون للتسجيل · 2️⃣ اضغط إيقاف · 3️⃣ اضغط حفظ أو حذف",
        sample_rate=16000,
        key=f"mic_{prompt.prompt_id}_{rec_nonce}",
    )

    pending: ProcessedAudio | None = None
    decode_error: str | None = None
    if audio_file is not None:
        try:
            pending = normalize_wav_bytes(audio_file.getvalue())
        except Exception as exc:
            decode_error = str(exc)

    save_col, discard_col = st.columns(2)
    with save_col:
        save_clicked = st.button(
            "✅ حفظ والانتقال للجملة التالية",
            type="primary",
            disabled=(pending is None),
            use_container_width=True,
        )
    with discard_col:
        discard_clicked = st.button(
            "🗑️ حذف وإعادة التسجيل",
            disabled=(audio_file is None),
            use_container_width=True,
        )

    if discard_clicked:
        st.session_state.rec_nonce = rec_nonce + 1
        st.rerun()

    if decode_error:
        st.error(f"تعذر قراءة التسجيل ({decode_error}). اضغط حذف وحاول مرة أخرى.")
        return

    if pending is not None:
        if save_clicked:
            if pending.is_too_short:
                st.error("التسجيل قصير جداً للحفظ. من فضلك أعد التسجيل.")
            else:
                _save_and_advance(
                    storage, pending, prompt, selected_age_group, counts, prompts
                )

        if pending.is_too_short:
            st.warning(f"التسجيل قصير جداً ({pending.duration_sec:.2f} ثانية). يفضل إعادة التسجيل.")
        elif pending.is_too_quiet:
            st.warning("الصوت منخفض جداً أو صامت — تأكد من الميكروفون واقترب قليلاً.")
        elif pending.is_clipped:
            st.warning("الصوت مرتفع جداً وقد يحتوي على تشويش بسيط.")
        else:
            st.caption(f"مدة التسجيل: {pending.duration_sec:.2f} ثانية — جاهز للحفظ.")


if __name__ == "__main__":
    main()
