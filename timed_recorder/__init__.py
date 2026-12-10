"""Zero-build manual Start/Stop audio recorder component for Streamlit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit.components.v1 as components

_COMPONENT_DIR = Path(__file__).resolve().parent
_timed_recorder_func = components.declare_component(
    "timed_recorder",
    path=str(_COMPONENT_DIR),
)


def timed_recorder(
    prompt_id: str,
    max_duration_sec: float = 30.0,
    key: str | None = None,
) -> dict[str, Any] | None:
    """Render manual Arabic Start/Stop microphone recorder."""
    return _timed_recorder_func(
        prompt_id=prompt_id,
        max_duration_sec=float(max_duration_sec),
        key=key,
        default=None,
    )
