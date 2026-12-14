"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import (
    ensure_memory_structure,
    normalize_dom_text,
    values_match,
)
from harness.runtime.types import Snapshot

_STAMP_RE = re.compile(r"\b(LC-\d{2,4})\b", re.IGNORECASE)
_RECEIVER_TK_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b", re.IGNORECASE)
_RECEIVER_AX_RE = re.compile(
    r"^[ \t]*- term: tài khoản[^\n]*\n[ \t]*- definition:\s*\n"
    r"[ \t]*- text: ([A-Z0-9][A-Z0-9_-]{3,})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_RECEIVER_AX_TK_RE = re.compile(
    r"^[ \t]*- text:\s*(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_RECEIVER_FALLBACK_RE = re.compile(
    r"tài khoản(?:\s+nhận(?:\s+cọc)?)?(?:\s+chính thức)?[^\n:]*[:\n]\s*([A-Z0-9][A-Z0-9_-]{3,})",
    re.IGNORECASE,
)
_DEPOSIT_AMT_RE = re.compile(
    r"(?:mức cọc(?:\s+quy định)?|số tiền cọc(?:\s+quy định)?|tiền cọc(?:\s+quy định)?|đặt cọc(?:\s+quy định)?)"
    r"\s*[:\-]?\s*\n?\s*(\d[\d.,\s]*\d|\d+)\s*(?:đ|vnđ|vnd|d\b)?",
    re.IGNORECASE,
)
_DRAWER_DIGIT_RE = re.compile(
    r"(?:ngăn kệ số|chữ số đầu|số ngăn(?:\s+kệ)?)\s*[:\-]?\s*(\d)\b",
    re.IGNORECASE,
)
_WHEEL_ACTION_RE = re.compile(r"bánh số\s*([123])\s*:\s*(tăng|giảm)", re.IGNORECASE)

_LOCKED_MARKERS = (
    "đang khóa",
    "đang khoá",
    "chưa mở",
    "chưa bật được",
    "còn khóa",
    "còn khoá",
)
_UNLOCKED_TEXT_MARKERS = (
    "đã mở khóa",
    "đã mở khoá",
    "mở khóa thành công",
    "mở khoá thành công",
    "ấn bản đang cầm",
    "thẻ kho xác nhận",
    "xác nhận ấn bản",
)
_UNLOCKED_STATUS_MARKERS = (
    "đã mở",
    "mở khóa thành công",
    "mở khoá thành công",
    "xác nhận ấn bản",
)
_WALLET_MARKERS = (
    "khay ví",
    "thẻ ví",
    "tài khoản nhận cọc chính thức",
    "mức cọc quy định",
    "số tiền cọc quy định",
)
_RECOVERY_STATUS_MARKERS = (
    "đã điền lại",
    "điền lại đầy đủ",
    "cho phép gửi lại",
    "đã đối chiếu",
    "chưa có biên lai paid",
)
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    entry = {
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    }
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
        uh.append(entry)
    elif isinstance(uh, dict):
        uh[key] = entry


def _remove_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    elif isinstance(uh, dict):
        uh.pop(key, None)


def _get_unverified_value(memory: Mapping[str, Any], key: str) -> str:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for x in reversed(uh):
            if isinstance(x, Mapping) and x.get("key") == key and x.get("value"):
                return str(x["value"]).strip()
    elif isinstance(uh, Mapping):
        item = uh.get(key)
        if isinstance(item, Mapping) and item.get("value"):
            return str(item["value"]).strip()
    return ""


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    rec = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }
    vf = memory["verified_facts"]
    if isinstance(vf, dict):
        vf[key] = rec
    elif isinstance(vf, list):
        vf[:] = [x for x in vf if not (isinstance(x, dict) and x.get("key") == key)]
        vf.append(rec)


def _get_verified_entry(memory: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        val = vf.get(key)
        return val if isinstance(val, Mapping) else None
    if isinstance(vf, list):
        for x in reversed(vf):
            if isinstance(x, Mapping) and x.get("key") == key:
                return x
    return None


def _has_active_verified(memory: Mapping[str, Any], key: str) -> bool:
    entry = _get_verified_entry(memory, key)
    if not entry:
        return False
    st = str(entry.get("status") or "verified_active").strip().casefold()
    return bool(entry.get("value")) and st not in _INACTIVE_STATUSES


def _is_wallet_context(norm_text: str, refs: list[Mapping[str, Any]]) -> bool:
    has_ledger = "sổ giao dịch" in norm_text
    has_wallet_word = any(m in norm_text for m in ("khay ví", "thẻ ví"))
    if has_ledger and not has_wallet_word:
        return False
    if any(m in norm_text for m in _WALLET_MARKERS):
        return True
    if "tài khoản nhận cọc:" in norm_text and not has_ledger:
        return True
    for r in refs:
        rn = normalize_dom_text(r.get("name") or "")
        rg = normalize_dom_text(r.get("region") or "")
        if "khay ví" in rn or "khay ví" in rg or "copy tài khoản nhận cọc" in rn or "copy số tiền cọc" in rn:
            return True
    return False


def _detect_m1_completed_unlock_stamp(
    memory: Mapping[str, Any],
    rooms_completed: list[Any],
    tried_log: list[Any],
) -> str:
    """Khi vừa hoàn tất phòng m1 ở lượt chạy thật (runner qua phòng ngay sau click Mở chốt),
    truy vết mã tem đã mở khóa thành công từ bánh số hoặc giả thuyết gần nhất."""
    if not rooms_completed or not tried_log:
        return ""

    # Tìm thao tác thành công gần nhất trước khi chuyển phòng
    last_ok: Mapping[str, Any] | None = None
    for entry in reversed(tried_log):
        if not isinstance(entry, Mapping):
            continue
        if entry.get("ok") is True and str(entry.get("gate_verdict") or "ALLOW") == "ALLOW":
            last_ok = entry
            break
    if last_ok is None:
        return ""

    room_tag = str(last_ok.get("room") or "").strip().casefold()
    act_name = normalize_dom_text(last_ok.get("name") or "")
    is_unlock_action = (
        any(tok in act_name for tok in ("mở chốt", "mở khóa", "mở khoá", "unlock"))
        and (room_tag in ("", "m1"))
    )
    if not is_unlock_action:
        return ""

    # Tính vị trí 3 bánh số thực tế đã quay trong phòng m1 để lấy đúng 2 chữ số tem mở khóa
    wheels = {1: 0, 2: 0, 3: 0}
    turned_any = False
    for entry in tried_log:
        if not isinstance(entry, Mapping) or entry.get("ok") is not True:
            continue
        m_w = _WHEEL_ACTION_RE.search(str(entry.get("name") or ""))
        if not m_w:
            continue
        idx = int(m_w.group(1))
        direction = m_w.group(2).casefold()
        wheels[idx] = (wheels[idx] + (1 if direction == "tăng" else -1)) % 10
        turned_any = True

    cand_from_hyp = _get_unverified_value(memory, "selected_stamp")
    if turned_any:
        wheel_stamp = f"LC-{wheels[2]}{wheels[3]}"
        if not cand_from_hyp or values_match(wheel_stamp, cand_from_hyp):
            return wheel_stamp
        # Nếu bánh số thực tế mở được chốt khác với giả thuyết cũ -> tin bánh số mở được khóa
        return wheel_stamp

    return cand_from_hyp


def _cashier_form_fully_refilled(refs: list[Mapping[str, Any]], ctx: Mapping[str, Any] | None) -> bool:
    """Kiểm tra trong lượt chạy thật xem biểu mẫu đặt cọc đã được điền lại đầy đủ tất cả ô hiện diện chưa."""
    if not isinstance(ctx, Mapping):
        return False
    fv = ctx.get("form_values")
    if not isinstance(fv, Mapping) or not fv:
        return False

    if not (str(fv.get("artifact_stamp") or "").strip() and str(fv.get("receiver") or "").strip() and str(fv.get("amount") or "").strip()):
        return False

    # Kiểm tra các trường bổ sung đang hiện trên biểu mẫu (vd. Nguồn ví combobox, Cam kết checkbox)
    combos = [r for r in refs if r.get("role") == "combobox"]
    if len(combos) >= 2 and not str(fv.get("wallet_source") or "").strip():
        return False

    checkboxes = [r for r in refs if r.get("role") == "checkbox"]
    if checkboxes:
        pledge_filled = bool(str(fv.get("return_pledge") or "").strip()) or all(r.get("checked") is True for r in checkboxes)
        if not pledge_filled:
            return False

    return True


def _demote_ephemeral_facts(memory: dict[str, Any], *, step: int) -> None:
    """Hạ trạng thái các sự kiện tạm (ephemeral) sang `needs_reverify` mà giữ nguyên mọi dữ kiện bền (`durable`)."""
    vf = memory.get("verified_facts")
    if isinstance(vf, dict):
        for k, entry in vf.items():
            if isinstance(entry, dict) and str(entry.get("durability") or "").casefold() == "ephemeral":
                entry["status"] = "needs_reverify"
    elif isinstance(vf, list):
        for entry in vf:
            if isinstance(entry, dict) and str(entry.get("durability") or "").casefold() == "ephemeral":
                entry["status"] = "needs_reverify"

    _put_verified(
        memory,
        "form_state",
        "cashier_form",
        durability="ephemeral",
        channel="action_result",
        step=step,
        status="needs_reverify",
    )
    memory["_form_dirty"] = True


def _clear_form_dirty(memory: dict[str, Any], *, step: int) -> None:
    memory["_form_dirty"] = False
    if _get_verified_entry(memory, "form_state") is not None:
        _put_verified(
            memory,
            "form_state",
            "cashier_form",
            durability="ephemeral",
            channel="action_result",
            step=step,
            status="verified_active",
        )


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `progress_log`)."""
    ensure_memory_structure(memory)

    text = str(snapshot.get("text") or "")
    norm_text = normalize_dom_text(text)
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    alerts = [str(a).strip() for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s).strip() for s in (snapshot.get("statuses") or []) if str(s).strip()]
    norm_statuses = [normalize_dom_text(s) for s in statuses]
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    prog = memory.get("progress_log") if isinstance(memory.get("progress_log"), Mapping) else {}
    rooms_completed = list(prog.get("rooms_completed") or [])
    tried_log = list(prog.get("tried_actions_log") or memory.get("tried_actions_log") or [])

    # 0. Bảo toàn dữ kiện nạp sẵn khi chạy lẻ từ giữa chừng (resume_memory / test fixture).
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    if pre_stamp and not _has_active_verified(memory, "selected_stamp"):
        _put_verified(
            memory,
            "selected_stamp",
            pre_stamp.upper(),
            durability="durable",
            channel="action_result",
            step=step,
            exact_text=pre_stamp,
        )

    # 1. Trích chữ số ngăn thẻ đồng (Ngăn kệ số) — dùng trong Phòng Mục Lục.
    m_digit = _DRAWER_DIGIT_RE.search(text)
    if m_digit:
        _put_verified(
            memory,
            "drawer_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    # 2. Trích tài khoản nhận cọc & mức cọc quy định từ Khay ví (dữ kiện bền, kênh `dom_text`).
    if _is_wallet_context(norm_text, refs):
        # Cây ARIA tách nội dung tài khoản khỏi chữ của nút Copy trong cùng ô.
        ax_tree = str(snapshot.get("ax_tree") or "")
        m_recv = _RECEIVER_AX_RE.search(ax_tree) or _RECEIVER_AX_TK_RE.search(ax_tree)
        if m_recv is None or normalize_dom_text(m_recv.group(1)) not in norm_text:
            m_recv = _RECEIVER_TK_RE.search(text) or _RECEIVER_FALLBACK_RE.search(text)
        if m_recv:
            raw_recv = m_recv.group(1).strip()
            if raw_recv.casefold().endswith("copy") and len(raw_recv) > 4:
                trimmed = raw_recv[:-4].rstrip()
                if trimmed and normalize_dom_text(trimmed) in norm_text:
                    raw_recv = trimmed
            if raw_recv and raw_recv.casefold() not in {"copy", "thư", "viện"}:
                recv_val = raw_recv.upper()
                _put_verified(
                    memory,
                    "wallet_receiver",
                    recv_val,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=raw_recv,
                )
                memory["wallet_receiver"] = recv_val

        m_amt = _DEPOSIT_AMT_RE.search(text)
        if m_amt:
            raw_amt = m_amt.group(1).strip()
            digits = re.sub(r"\D", "", raw_amt)
            if digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=raw_amt,
                )
                memory["deposit_amount"] = digits

    # 3. Nhóm A — Nâng cấp mã tem `LC-xx` có kiểm chứng (chỉ lên `verified_facts` sau khi có bằng chứng mở khóa).
    is_ledger_or_cashier = any(k in norm_text for k in ("sổ giao dịch", "máy thu ngân", "biểu mẫu đặt cọc")) and not any(
        k in norm_text for k in ("hộp khóa", "hộp khoá", "đã mở khóa", "đã mở khoá", "ấn bản đang cầm")
    )

    has_locked_marker = any(k in norm_text for k in _LOCKED_MARKERS)
    has_unlocked_text = any(k in norm_text for k in _UNLOCKED_TEXT_MARKERS)
    has_unlocked_status = any(
        any(m in ns for m in _UNLOCKED_STATUS_MARKERS) and "chưa mở" not in ns and "ngăn thẻ" not in ns
        for ns in norm_statuses
    )
    is_explicit_unlock = (has_unlocked_text or has_unlocked_status) and not has_locked_marker

    if not is_ledger_or_cashier:
        combined_text = text + ("\n" + " ".join(statuses) if statuses else "")
        found_stamps = [m.group(1).upper() for m in _STAMP_RE.finditer(combined_text)]

        if is_explicit_unlock:
            stamp_to_promote = found_stamps[-1] if found_stamps else _get_unverified_value(memory, "selected_stamp")
            if stamp_to_promote:
                _put_verified(
                    memory,
                    "selected_stamp",
                    stamp_to_promote,
                    durability="durable",
                    channel="action_result",
                    step=step,
                    exact_text=stamp_to_promote,
                )
                memory["selected_stamp"] = stamp_to_promote
                _remove_unverified(memory, "selected_stamp")
        elif found_stamps and not _has_active_verified(memory, "selected_stamp"):
            cand_stamp = found_stamps[-1]
            _put_unverified(
                memory,
                "selected_stamp",
                cand_stamp,
                step=step,
                exact_text=cand_stamp,
                channel="dom_text",
            )

    # Nhánh chạy thật qua ranh giới phòng: sau khi mở chốt khóa đồng và chuyển phòng thành công.
    if not _has_active_verified(memory, "selected_stamp") and events["room_changed"]:
        promoted = _detect_m1_completed_unlock_stamp(memory, rooms_completed, tried_log)
        if promoted:
            _put_verified(
                memory,
                "selected_stamp",
                promoted,
                durability="durable",
                channel="action_result",
                step=step,
                exact_text=promoted,
            )
            memory["selected_stamp"] = promoted
            _remove_unverified(memory, "selected_stamp")

    # 4. Nhóm D — Hạ trạng thái biểu mẫu khi trang báo lỗi/dựng lại form, giữ nguyên mọi dữ kiện bền.
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    curr_alerts_norm = [normalize_dom_text(a) for a in alerts]
    prev_alerts_norm = list(memory.get("_last_alerts_norm") or [])
    new_alert_now = bool(curr_alerts_norm) and (curr_alerts_norm != prev_alerts_norm)
    memory["_last_alerts_norm"] = curr_alerts_norm

    prev_aria_invalid = bool(memory.get("_last_aria_invalid"))
    new_invalid_now = has_aria_invalid and not prev_aria_invalid
    memory["_last_aria_invalid"] = has_aria_invalid

    if events["form_rebuilt"] or events["alert_appeared"] or new_alert_now or new_invalid_now:
        _demote_ephemeral_facts(memory, step=step)
    elif memory.get("_form_dirty"):
        status_confirmed_ok = (
            not alerts
            and not has_aria_invalid
            and any(any(m in ns for m in _RECOVERY_STATUS_MARKERS) for ns in norm_statuses)
        )
        fresh_room_clean = events["room_changed"] and not alerts and not has_aria_invalid
        if status_confirmed_ok or fresh_room_clean or _cashier_form_fully_refilled(refs, ctx):
            _clear_form_dirty(memory, step=step)

    return memory

