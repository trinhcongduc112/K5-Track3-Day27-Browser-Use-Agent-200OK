"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

REQUIRED_SELECTORS: tuple[str, ...] = (
    "#member-id",
    "#member-password",
    "#booking-ref",
    "#btn-checkin-submit",
)
KIOSK_BUTTON_NAME = "Trạm kiểm thẻ thành viên"


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright tĩnh ($0, < 1s) ở Tiền Sảnh v1; trả `fallback_to_agent=True` khi DOM biến đổi."""
    member_id = str(credentials.get("member_id") or "").strip()
    password = str(credentials.get("password") or "")
    booking_code = str(credentials.get("booking_code") or "").strip()
    if not (member_id and password and booking_code):
        return _fallback("INVALID_CREDENTIALS", "Thiếu thông tin đăng nhập đầu vào → chuyển sang vòng lặp Agent.")

    try:
        # Nếu biểu mẫu tĩnh chưa hiển thị, mở cận cảnh Trạm kiểm thẻ trước khi kiểm tra selector.
        member_loc = page.locator("#member-id")
        need_open = member_loc.count() != 1 or not member_loc.is_visible()
        if need_open:
            kiosk_btn = page.get_by_role("button", name=KIOSK_BUTTON_NAME, exact=True)
            if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
                kiosk_btn.click(timeout=2000)

        # Chỉ thực thi khi cả 4 selector cố định đều tồn tại duy nhất và đang hiển thị.
        for sel in REQUIRED_SELECTORS:
            loc = page.locator(sel)
            if loc.count() != 1 or not loc.is_visible():
                return _fallback(
                    "NOT_FOUND",
                    f"Selector cố định {sel} không khớp duy nhất hoặc đang ẩn → chuyển sang vòng lặp Agent.",
                )

        page.locator("#member-id").fill(member_id, timeout=3000)
        page.locator("#member-password").fill(password, timeout=3000)
        page.locator("#booking-ref").fill(booking_code, timeout=3000)
        page.locator("#btn-checkin-submit").click(timeout=3000)
    except Exception as exc:  # noqa: BLE001
        first_line = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
        return _fallback("EXEC_ERROR", f"Lỗi thực thi script Tiền Sảnh ({first_line}) → chuyển sang Agent.")

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã hoàn tất gửi biểu mẫu Tiền Sảnh bằng kịch bản tĩnh $0.",
    }

