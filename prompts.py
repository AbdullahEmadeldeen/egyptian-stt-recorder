"""Prompt loading and coverage-aware random sentence selection."""

from __future__ import annotations

import csv
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PromptItem:
    prompt_id: str
    prompt_text: str
    family_id: str
    category: str


def default_prompts_path() -> Path:
    """Prefer STT_V1 generated prompts when inside repo; fall back to bundled prompts.csv."""
    here = Path(__file__).resolve().parent
    for candidate in (
        here.parent / "data" / "generated" / "prompts_draft.csv",
        here.parent / "STT_V1" / "data" / "generated" / "prompts_draft.csv",
    ):
        if candidate.exists():
            return candidate
    return here / "prompts.csv"


def load_prompts(csv_path: Path | None = None) -> list[PromptItem]:
    """Load unique prompts from CSV."""
    path = csv_path or default_prompts_path()
    items: list[PromptItem] = []
    seen_ids: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            pid = (row.get("prompt_id") or "").strip()
            text = (row.get("prompt_text") or "").strip()
            if not pid or not text or pid in seen_ids:
                continue
            seen_ids.add(pid)
            items.append(
                PromptItem(
                    prompt_id=pid,
                    prompt_text=text,
                    family_id=(row.get("family_id") or "").strip(),
                    category=(row.get("category") or "").strip(),
                )
            )
    if not items:
        raise ValueError(f"No prompts found in {path}")
    return items


def select_next_prompt(
    prompts: list[PromptItem],
    recorded_counts: Counter[str],
    session_seen_ids: set[str] | None = None,
    mode: str = "balanced_random",
    rng: random.Random | None = None,
) -> PromptItem:
    """Pick a random sentence, optionally prioritizing under-recorded prompts.

    - balanced_random: randomly picks from prompts at the minimum recording count
      among unseen prompts in this browser session (falls back to all prompts if
      the user already saw every prompt in the session).
    - pure_random: uniform random choice among unseen prompts in this session.
    """
    generator = rng or random.SystemRandom()
    seen = session_seen_ids or set()
    candidates = [p for p in prompts if p.prompt_id not in seen]
    if not candidates:
        candidates = list(prompts)

    if mode == "pure_random":
        return generator.choice(candidates)

    min_count = min(recorded_counts.get(p.prompt_id, 0) for p in candidates)
    # Include the lowest tier (and +1 if very few remain) for unpredictability.
    lowest_tier = [p for p in candidates if recorded_counts.get(p.prompt_id, 0) <= min_count]
    return generator.choice(lowest_tier)
