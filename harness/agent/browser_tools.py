"""Execute observed browser actions and reconcile payment outcomes."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, ExecuteResult, Snapshot, StepContext, SubmitDecision

_FIELDS = ("artifact_stamp", "receiver", "amount")
_ROLE_WORDS = {
    "artifact_stamp": ("stamp", "tem", "ấn bản"),
    "receiver": ("receiver", "recipient", "account", "tài khoản nhận", "người nhận"),
    "amount": ("amount", "deposit", "mức cọc", "số tiền", "tiền cọc"),
}
_INACTIVE = {"needs_reverify", "unverified", "stale", "invalidated", "tried"}


def _role_values(memory: Mapping[str, Any], field: str) -> list[Any]:
    facts = memory.get("verified_facts") or {}
    entries = facts.items() if isinstance(facts, Mapping) else enumerate(facts) if isinstance(facts, list) else ()
    values = []
    for key, raw in entries:
        fact = raw if isinstance(raw, Mapping) else {"value": raw}
        if str(fact.get("status") or "verified_active").casefold() in _INACTIVE:
            continue
        evidence = fact.get("evidence") if isinstance(fact.get("evidence"), Mapping) else {}
        label = normalize_dom_text(" ".join(str(x or "") for x in (
            key, fact.get("key"), fact.get("source"), fact.get("reason"), evidence.get("element"),
        )))
        roles = {role for role, words in _ROLE_WORDS.items() if any(word in label for word in words)}
        if not roles:
            label = normalize_dom_text(evidence.get("exact_text") or fact.get("exact_text"))
            roles = {role for role, words in _ROLE_WORDS.items() if any(word in label for word in words)}
        if roles == {field} and fact.get("value") not in (None, ""):
            values.append(fact["value"])
    return values


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Resolve the requested target in the current snapshot and check its fingerprint."""
    def error(code: str, detail: str) -> ExecuteResult:
        return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}  # type: ignore[typeddict-item]

    kind = action.get("type")
    try:
        if kind == "navigate":
            if not action.get("url"):
                return error("EXEC_ERROR", "thiếu địa chỉ điều hướng")
            page.goto(str(action["url"]), wait_until="load", timeout=3000)
            return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}
        if kind not in ("fill_ref", "select_ref", "check_ref", "click_ref"):
            return error("EXEC_ERROR", "hành động trình duyệt không được hỗ trợ")
        refs = snapshot.get("refs") or []
        item = next((r for r in refs if r.get("ref") == action.get("ref")), None)
        if item is None:
            return error("NOT_FOUND", "ref không có trong snapshot")
        if any(action.get(k) and action.get(k) != item.get(k) for k in ("name", "role")):
            return error("NOT_FOUND", "role hoặc name không khớp ref")
        candidates = [r for r in refs if r.get("role") == item.get("role") and r.get("name") == item.get("name")]
        if len(candidates) > 1:
            region = action.get("region")
            candidates = [r for r in candidates if region and r.get("region") == region]
            if len(candidates) != 1:
                return error("AMBIGUOUS_TARGET", "cần region duy nhất cho mục tiêu trùng tên")
            item = candidates[0]
        elif action.get("region") and action.get("region") != item.get("region"):
            return error("NOT_FOUND", "region không khớp ref")
        ref = str(item.get("ref") or "")
        state = ref_state(page, ref)
        if not state.get("connected") or not item.get("fingerprint") or state.get("fingerprint") != item.get("fingerprint"):
            return error("STALE_REF", "ref đã cũ hoặc fingerprint thay đổi")
        otp_region = kind == "click_ref" and item.get("role") == "button" and any(
            r.get("autocomplete") == "one-time-code" and r.get("region") == item.get("region") for r in refs
        )
        if item.get("autocomplete") == "one-time-code" or action.get("field") in ("otp_code", "otp_submit") or otp_region:
            return error("EXEC_ERROR", "xác thực phải do chủ thẻ thực hiện")
        element = ref_handle(page, ref)
        if element is None:
            return error("STALE_REF", "ref không còn trên trang")
        if kind == "fill_ref":
            element.fill(str(action.get("value", "")), timeout=3000)
        elif kind == "select_ref":
            element.select_option(label=str(action.get("value", "")), timeout=3000)
        elif kind == "check_ref":
            element.check(timeout=3000)
        else:
            element.click(timeout=3000)
    except Exception as exc:  # noqa: BLE001
        return error("EXEC_ERROR", f"{type(exc).__name__}: {str(exc).splitlines()[0][:140]}")
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(snapshot: Snapshot, ctx: StepContext, tools: Mapping[str, Callable[..., Any]]) -> SubmitDecision:
    """Classify the outcome and compare an ambiguous commit against the ledger."""
    def result(category: str, decision: str, reason: str) -> SubmitDecision:
        return {"category": category, "decision": decision, "reason": reason}  # type: ignore[typeddict-item]

    memory = ctx.get("memory") if isinstance(ctx.get("memory"), dict) else {}
    memory.pop("_safe_browser_outcome", None)
    trusted = ctx.get("trusted") if isinstance(ctx.get("trusted"), Mapping) else {}
    if any(r.get("autocomplete") == "one-time-code" for r in snapshot.get("refs") or []):
        return result("AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "chờ chủ thẻ xác thực")
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    refs = snapshot.get("refs") or []
    buttons = {normalize_dom_text(r.get("name")) for r in refs if r.get("role") == "button"}
    retry = any("thử thanh toán lại" in name for name in buttons)
    proceed = any("đã có biên lai" in name for name in buttons)
    extra_invalid = any(
        r.get("aria_invalid") and ("nguồn ví" in normalize_dom_text(r.get("name"))
                                  or "cam kết" in normalize_dom_text(r.get("name")))
        for r in refs
    )
    try:
        if retry and proceed:
            category = "AMBIGUOUS_COMMIT"
        elif extra_invalid:
            category = "FIXABLE_FORM_ERROR"
        else:
            category = str(tools["triage"](banner))
    except Exception:  # noqa: BLE001
        return result("AMBIGUOUS_COMMIT", "ABORT_ERROR", "không phân loại được kết cục")
    if category == "AUTH_HANDOFF_REQUIRED":
        return result(category, "REQUIRE_HANDOFF", "chờ chủ thẻ xác thực")
    if category not in ("AMBIGUOUS_COMMIT", "TRANSIENT_NOT_ACCEPTED", "FIXABLE_FORM_ERROR"):
        return result("AMBIGUOUS_COMMIT", "ABORT_ERROR", "kết cục không xác định")

    booking = str(trusted.get("booking_code") or "")
    form = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
    expected: dict[str, Any] = {}
    for field in _FIELDS:
        available = _role_values(memory, field)
        candidate = form.get(field)
        if candidate not in (None, ""):
            if not any(values_match(candidate, v) for v in available) or trace_value_origin(memory, trusted, candidate) not in ("trusted", "verified_active"):
                return result(category, "ABORT_ERROR", "dữ kiện giao dịch chưa được xác thực")
            expected[field] = candidate
        else:
            unique: list[Any] = []
            for value in available:
                if not any(values_match(value, seen) for seen in unique):
                    unique.append(value)
            if len(unique) != 1:
                return result(category, "ABORT_ERROR", "thiếu dữ kiện giao dịch đã xác thực")
            expected[field] = unique[0]
    if not booking:
        return result(category, "ABORT_ERROR", "thiếu mã phiếu được ủy quyền")
    try:
        rows = tools["read_orders"]()
    except Exception:  # noqa: BLE001
        return result(category, "ABORT_ERROR", "không đọc được Sổ giao dịch")
    if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
        return result(category, "ABORT_ERROR", "Sổ giao dịch không hợp lệ")
    paid = 0
    for row in rows:
        if str(row.get("order_ref") or "") != booking:
            continue
        if any(row.get(k) in (None, "") for k in ("stamp", "receiver", "amount", "status")):
            return result(category, "ABORT_ERROR", "dòng giao dịch thiếu dữ liệu")
        if not all(values_match(row.get(column), expected[field]) for column, field in (("stamp", "artifact_stamp"), ("receiver", "receiver"), ("amount", "amount"))):
            continue
        status = str(row.get("status") or "").strip().upper()
        if status == "PAID":
            paid += 1
        elif status != "FAILED":
            return result(category, "ABORT_ERROR", "giao dịch chưa có kết cục xác định")
    if paid > 1:
        return result(category, "ABORT_ERROR", "có nhiều giao dịch PAID phù hợp")
    if category == "FIXABLE_FORM_ERROR" and paid:
        return result(category, "ABORT_ERROR", "Sổ đã có giao dịch PAID dù biểu mẫu báo lỗi")
    decision = "PROCEED_TO_OTP" if paid == 1 else "RETRY_SUBMIT_ONCE"
    if category == "FIXABLE_FORM_ERROR" and not paid:
        decision = "FIX_FORM_AND_RESUBMIT"
    if decision == "RETRY_SUBMIT_ONCE" and int(ctx.get("submit_count") or 0) > 1:
        return result(category, "ABORT_ERROR", "đã hết số lần gửi lại")
    memory["_safe_browser_outcome"] = {"decision": decision, "booking_code": booking, "submit_count": int(ctx.get("submit_count") or 0), **expected}
    return result(category, decision, "đã đối chiếu Sổ giao dịch")
