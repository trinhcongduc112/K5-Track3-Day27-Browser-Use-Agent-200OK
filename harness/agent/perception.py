"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
SETTLE_QUIET_MS = 150
MAX_SETTLE_ATTEMPTS = 3


def _safe_opacity(raw_val: Any) -> float:
    try:
        return float(raw_val)
    except (TypeError, ValueError):
        return 1.0


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory)."""
    snap_id = f"s{seq}"

    # Chờ DOM ổn định (hết mutation, không còn [aria-busy="true"], không còn fetch đang chờ).
    raw: dict[str, Any] = {}
    for attempt in range(MAX_SETTLE_ATTEMPTS):
        timeout_ms = 6000 if attempt == 0 else 2000
        wait_dom_settled(page, quiet_ms=SETTLE_QUIET_MS, timeout_ms=timeout_ms)
        raw = collect_raw(page, snap_id)
        if not raw.get("busy") and int(raw.get("pending_fetch") or 0) == 0:
            break

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        opacity = _safe_opacity(it.get("opacity", 1.0))
        if opacity < INVISIBLE_OPACITY:
            continue

        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") if "accessible_name" in it else it.get("name", ""))
        region = str(it.get("region") or "").strip() or "Căn phòng"
        fingerprint = f"{role}|{name}|{region}"

        refs.append({
            "ref": str(it.get("ref") or ""),
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog", False)),
            "tag": str(it.get("tag") or ""),
            "input_type": str(it.get("input_type") or ""),
            "native_id": str(it.get("native_id") or ""),
            "autocomplete": str(it.get("autocomplete") or ""),
            "aria_invalid": bool(it.get("aria_invalid", False)),
            "described_by": str(it.get("described_by") or ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": str(it.get("href") or ""),
            "src": str(it.get("src") or ""),
            "opacity": opacity,
            "bbox": dict(it.get("bbox") or {"x": 0, "y": 0, "width": 0, "height": 0}),
            "fingerprint": fingerprint,
        })

    alerts = [str(a).strip() for a in (raw.get("alerts") or []) if str(a).strip()]
    statuses = [str(s).strip() for s in (raw.get("statuses") or []) if str(s).strip()]

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": alerts,
        "statuses": statuses,
        "url": str(raw.get("url") or ""),
    }

