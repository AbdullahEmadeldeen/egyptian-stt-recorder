"""مسجل الصوت المصري المجهول — مرتبط بجوجل درايف."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import streamlit as st

from audio_utils import ProcessedAudio, decode_base64_wav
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
    st.session_state.last_processed_capture_id = None
    st.session_state.pending_audio = None


def _save_and_advance(
    storage: StorageBackend,
    pending: ProcessedAudio,
    prompt: PromptItem,
    age_group: str,
    counts: Counter[str],
    prompts: list[PromptItem],
) -> None:
    with st.spinner("جاري حفظ التسجيل..."):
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
    )

    st.markdown(
        """
        <style>
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stSidebar"] {
            direction: rtl;
            text-align: right;
        }
        div[data-testid="stRadio"] > div {
            direction: rtl;
            justify-content: flex-start;
        }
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
            font-size: 0.92rem;
            opacity: 0.85;
            text-align: center;
            margin-bottom: 12px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title("🎙️ مسجل الصوت المصري")
    st.markdown(
        '<div class="privacy-note">'
        "لا يلزم تسجيل دخول ولا يتم جمع أي بيانات شخصية — يتم حفظ الصوت والفئة العمرية فقط."
        "</div>",
        unsafe_allow_html=True,
    )

    prompts = get_prompts()
    storage, storage_notice = get_storage()
    counts = _refresh_counts(storage)

    selected_age_group: str | None = st.radio(
        "اختر الفئة العمرية (مجهول تماماً — لتحليل البيانات فقط):",
        options=list(AGE_GROUPS.keys()),
        index=None,
        horizontal=True,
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

    st.markdown(
        f'<div class="prompt-card" lang="ar" dir="rtl">{prompt.prompt_text}</div>',
        unsafe_allow_html=True,
    )

    col_skip, col_info = st.columns([1, 2])
    with col_skip:
        if st.button("🔀 جملة أخرى", use_container_width=True):
            _pick_new_prompt(prompts, counts)
            st.rerun()
    with col_info:
        existing_n = counts.get(prompt.prompt_id, 0)
        st.caption(f"عدد التسجيلات السابقة لهذه الجملة: **{existing_n}**")

    if st.session_state.get("last_saved_msg"):
        st.success(st.session_state.pop("last_saved_msg"))

    if selected_age_group is None:
        st.info("👆 اختر الفئة العمرية بالأعلى أولاً لتفعيل أزرار التسجيل (تظل محفوظة طوال الجلسة).")
        return

    capture = timed_recorder(
        prompt_id=prompt.prompt_id,
        max_duration_sec=30.0,
        key=f"rec_{prompt.prompt_id}",
    )
    if isinstance(capture, dict) and capture.get("wav_b64"):
        capture_id = capture.get("capture_id")
        if capture_id != st.session_state.get("last_processed_capture_id"):
            st.session_state.last_processed_capture_id = capture_id
            try:
                st.session_state.pending_audio = decode_base64_wav(capture["wav_b64"])
            except Exception as exc:
                st.error(f"تعذر قراءة التسجيل: {exc}")
                st.session_state.pending_audio = None

    pending = st.session_state.get("pending_audio")
    if pending is not None:
        if pending.is_too_short:
            st.warning(f"التسجيل قصير جداً ({pending.duration_sec:.2f} ثانية). من فضلك سجل مرة أخرى.")
        elif pending.is_too_quiet:
            st.warning("الصوت منخفض جداً أو صامت — تأكد من الميكروفون واقترب قليلاً.")
        elif pending.is_clipped:
            st.warning("الصوت مرتفع جداً وقد يحتوي على تشويش بسيط.")

        st.audio(pending.wav_bytes, format="audio/wav")
        st.caption(f"مدة التسجيل: {pending.duration_sec:.2f} ثانية")

        save_col, discard_col = st.columns([2, 1])
        with save_col:
            if st.button("✅ حفظ والانتقال للجملة التالية", type="primary", use_container_width=True):
                if pending.is_too_short:
                    st.error("التسجيل قصير جداً للحفظ. من فضلك أعد التسجيل.")
                else:
                    _save_and_advance(
                        storage, pending, prompt, selected_age_group, counts, prompts
                    )
        with discard_col:
            if st.button("🗑️ حذف وإعادة التسجيل", use_container_width=True):
                st.session_state.pending_audio = None
                st.rerun()


if __name__ == "__main__":
    main()
