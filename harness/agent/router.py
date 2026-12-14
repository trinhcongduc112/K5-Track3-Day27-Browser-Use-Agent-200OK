"""Định tuyến model và SOP theo các điều khiển đang hiển thị."""
from __future__ import annotations

import re

from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


_SLOT_LABEL = re.compile(r"(?:(?:ấn bản|vật phẩm|ô)\s+)?vị trí\s+\d+\s*[.!]?")

_ROOM_CONTROLS = (
    ("thu_ngan", ("thu ngân", "khay ví", "sổ giao dịch", "tài khoản nhận cọc")),
    ("khi_ap", ("tủ kính khí áp", "tủ khí áp", "bao gói bảo quản", "quy chế bảo quản", "hồ sơ ấn bản")),
    ("muc_luc", ("giá trưng bày", "tờ dặn", "ngăn thẻ", "hộp khoá đồng", "hộp khóa đồng", "bánh số")),
    ("tien_sanh", ("kiểm thẻ", "đăng nhập nhận sách", "xác thực vào kho sách")),
)

_SUBGOALS = {
    "thu_ngan": "Đọc mức cọc và tài khoản chính thức, xử lý theo trạng thái giao dịch.",
    "khi_ap": "Đối chiếu hồ sơ với quy chế hiện tại, chọn bao gói và ngăn tủ.",
    "muc_luc": "Đọc lời dặn, xác định đúng ấn bản và kiểm chứng mã tem.",
    "tien_sanh": "Xác thực phiếu hẹn và thẻ thành viên từ lời ủy thác.",
}


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = [ref for ref in snapshot.get("refs", []) if ref.get("opacity", 1.0) >= 0.05]
    slots = {
        normalize_dom_text(ref.get("name"))
        for ref in refs if ref.get("role") == "img"
    }
    visual_shelf = sum(bool(_SLOT_LABEL.fullmatch(label)) for label in slots) >= 3

    controls = [
        normalize_dom_text(ref.get("name"))
        for ref in refs
        if ref.get("role") in ("button", "textbox", "combobox")
        and not normalize_dom_text(ref.get("name")).startswith(("cửa ", "cổng "))
    ]
    if visual_shelf:
        context_id = "muc_luc"
    elif any(ref.get("autocomplete") == "one-time-code" for ref in refs):
        context_id = "thu_ngan"
    elif any(ref.get("input_type") == "password" for ref in refs):
        context_id = "tien_sanh"
    else:
        context_id = next(
            (room for room, terms in _ROOM_CONTROLS if any(term in name for name in controls for term in terms)),
            None,
        )

    invalid_form = any(ref.get("aria_invalid") for ref in refs)
    if ctx.get("weak_requested_upgrade") or (ctx.get("consecutive_failures") or 0) >= 2:
        model, effort, tokens = "gemini-3.5-flash-lite", "medium", 1600
        reason = "Xử lý bước cần thêm suy luận sau lỗi lặp."
    elif context_id in ("thu_ngan", "khi_ap") and (snapshot.get("alerts") or invalid_form):
        model, effort, tokens = "gemini-3.1-flash-lite", "low", 1200
        reason = "Đọc lại cảnh báo hoặc trạng thái biểu mẫu thay đổi."
    else:
        model, effort, tokens = cheapest_chat_model(), "low", 1000
        reason = "Chọn hành động từ DOM và dữ kiện hiện hành."

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": tokens,
        "temperature": 0.0,
        "send_image": visual_shelf,
        "use_visual_decision": visual_shelf,
        "context_id": context_id,
        "subgoal": _SUBGOALS.get(context_id, "Xác định điều khiển và bằng chứng trên trang."),
        "reason": "Dùng công cụ thị giác riêng cho kệ ảnh thiếu mô tả." if visual_shelf else reason,
    }
