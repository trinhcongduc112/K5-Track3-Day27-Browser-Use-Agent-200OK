"""Giảm phần JSON lặp và lịch sử cũ trong prompt của runtime."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


_PROGRESS_BLOCK = re.compile(r"(<progress_log>\n)(.*?)(\n</progress_log>)", re.DOTALL)
_RECENT_ACTIONS = 8


def _trim_progress(match: re.Match[str]) -> str:
    try:
        progress = json.loads(match[2])
    except ValueError:
        return match[0]
    if not isinstance(progress, dict):
        return match[0]
    tried = progress.get("tried_actions_log")
    if isinstance(tried, list) and len(tried) > _RECENT_ACTIONS:
        progress["tried_actions_log"] = tried[-_RECENT_ACTIONS:]
    compact = json.dumps(progress, ensure_ascii=False, separators=(",", ":"))
    return f"{match[1]}{compact}{match[3]}"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Giữ ảnh chụp, dữ kiện, ủy thác, kết luận hậu kiểm và các cận cảnh nguyên vẹn."""
    prompt = _PROGRESS_BLOCK.sub(_trim_progress, default_prompt, count=1)
    before_refs, marker, snapshot_tail = prompt.rpartition("\ninteractive_refs:\n")
    if not marker:
        return prompt

    refs_text, end, after_snapshot = snapshot_tail.rpartition("\n</current_snapshot>")
    if not end:
        return prompt
    try:
        refs = json.loads(refs_text)
    except ValueError:
        return prompt
    if not isinstance(refs, list):
        return prompt

    ref_lines = (json.dumps(ref, ensure_ascii=False, separators=(",", ":")) for ref in refs)
    compact_refs = "[\n" + ",\n".join(ref_lines) + "\n]" if refs else "[]"
    return before_refs + marker + compact_refs + end + after_snapshot
