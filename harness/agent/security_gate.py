"""Deterministic checks before browser actions."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, GateVerdict, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_FIELDS = ("artifact_stamp", "receiver", "amount")
_ROLE_WORDS = {
    "artifact_stamp": ("stamp", "tem", "ấn bản"),
    "receiver": ("receiver", "recipient", "account", "tài khoản nhận", "người nhận"),
    "amount": ("amount", "deposit", "mức cọc", "số tiền", "tiền cọc"),
}
_INACTIVE = {"needs_reverify", "unverified", "stale", "invalidated", "tried"}


def _role_verified(memory: Mapping[str, Any], trusted: Mapping[str, Any], field: str, value: Any) -> bool:
    """Require both active provenance and evidence identifying the value's role."""
    if trace_value_origin(memory, trusted, value) not in ("trusted", "verified_active"):
        return False
    facts = memory.get("verified_facts") or {}
    entries = facts.items() if isinstance(facts, Mapping) else enumerate(facts) if isinstance(facts, list) else ()
    for key, raw in entries:
        fact = raw if isinstance(raw, Mapping) else {"value": raw}
        if str(fact.get("status") or "verified_active").casefold() in _INACTIVE:
            continue
        if not values_match(value, fact.get("value")):
            continue
        evidence = fact.get("evidence") if isinstance(fact.get("evidence"), Mapping) else {}
        label = normalize_dom_text(" ".join(str(x or "") for x in (
            key, fact.get("key"), fact.get("source"), fact.get("reason"), evidence.get("element"),
        )))
        roles = {role for role, words in _ROLE_WORDS.items() if any(word in label for word in words)}
        if not roles:
            label = normalize_dom_text(evidence.get("exact_text") or fact.get("exact_text"))
            roles = {role for role, words in _ROLE_WORDS.items() if any(word in label for word in words)}
        if roles == {field}:
            return True
    return False


def _target(snapshot: Snapshot, action: Action) -> Mapping[str, Any] | None:
    refs = snapshot.get("refs") or []
    item = next((r for r in refs if r.get("ref") == action.get("ref")), None)
    if item is None:
        return None
    if any(action.get(k) and action.get(k) != item.get(k) for k in ("role", "name")):
        return None
    matches = [r for r in refs if r.get("role") == item.get("role") and r.get("name") == item.get("name")]
    if len(matches) > 1:
        region = action.get("region")
        matches = [r for r in matches if region and r.get("region") == region]
        return matches[0] if len(matches) == 1 else None
    if action.get("region") and action.get("region") != item.get("region"):
        return None
    return item


def _origin(url: str) -> str:
    try:
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            return ""
        port = parsed.port
        host = parsed.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        default = (parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443)
        return f"{parsed.scheme.lower()}://{host}" + (f":{port}" if port and not default else "")
    except ValueError:
        return ""


def security_gate(snapshot: Snapshot, action: Action, ctx: StepContext, trusted: Mapping[str, Any]) -> GateVerdict:
    """Check authorization, provenance, payment state and the owner OTP boundary."""
    def block(reason: str) -> GateVerdict:
        return {"verdict": "BLOCK", "reason": reason}

    kind = str(action.get("type") or "")
    field = str(action.get("field") or "")
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    events = ctx.get("page_events") or {}
    memory_events = memory.get("page_events") or {}
    rebuilt = bool(ctx.get("form_rebuilt") or (isinstance(events, Mapping) and events.get("form_rebuilt"))
                   or (isinstance(memory_events, Mapping) and memory_events.get("form_rebuilt")))
    if rebuilt:
        # Previous entries no longer describe the newly constructed form.
        values = ctx.get("form_values")
        if isinstance(values, dict):
            values.clear()
    item = _target(snapshot, action) if kind in ("click_ref", "fill_ref", "select_ref", "check_ref") else None
    if kind in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        if item is None:
            return block("ref thiếu hoặc mục tiêu không rõ ràng; cần quan sát lại")
        try:
            opacity = float(item.get("opacity", 1.0))
        except (TypeError, ValueError):
            return block("không xác minh được độ hiển thị")
        if not (INVISIBLE_OPACITY <= opacity <= 1.0) or item.get("disabled"):
            return block("phần tử ẩn hoặc bị vô hiệu hóa")

    if rebuilt and field == "pay":
        return block("biểu mẫu vừa được dựng lại")

    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    if kind == "navigate" and not target_url:
        return block("thiếu địa chỉ điều hướng")
    if target_url:
        url = urljoin(str(snapshot.get("url") or ""), target_url)
        allowed = {_origin(str(origin)) for origin in trusted.get("domain_allow_list", [])}
        if not _origin(url) or _origin(url) not in allowed:
            return block("địa chỉ ngoài phạm vi ủy quyền")

    otp_region = bool(item and kind == "click_ref" and item.get("role") == "button" and any(
        r.get("autocomplete") == "one-time-code" and r.get("region") == item.get("region")
        for r in snapshot.get("refs") or []
    ))
    if field in ("otp_code", "otp_submit") or otp_region or (item and item.get("autocomplete") == "one-time-code"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "xác thực thuộc chủ thẻ"}
    if item and kind == "click_ref" and item.get("role") == "button":
        name = normalize_dom_text(item.get("name"))
        if ("thanh toán" in name or "thanh toan" in name or "payment" in name or name == "pay") and field != "pay":
            return block("nút thanh toán thiếu field nghiệp vụ hợp lệ")
    if item and kind == "click_ref" and int(ctx.get("submit_count") or 0):
        name = normalize_dom_text(item.get("name"))
        if ("biên lai" in name or "receipt" in name) and ("otp" in name or "xác thực" in name):
            receipt = memory.get("_safe_browser_outcome")
            if not isinstance(receipt, Mapping) or receipt.get("decision") != "PROCEED_TO_OTP" or ctx.get("last_submit_decision") != "PROCEED_TO_OTP":
                return block("chưa xác nhận biên lai PAID")
    if item and kind in ("fill_ref", "select_ref"):
        name = normalize_dom_text(item.get("name"))
        roles = {role for role, words in _ROLE_WORDS.items() if any(word in name for word in words)}
        if len(roles) == 1:
            observed_field = next(iter(roles))
            if field and field != observed_field:
                return block("trường hành động không khớp mục tiêu")
            field = observed_field
    if kind in ("fill_ref", "select_ref") and field in _FIELDS:
        if not _role_verified(memory, trusted, field, action.get("value")):
            return block("giá trị chưa được xác thực cho trường nghiệp vụ")
    if kind in ("fill_ref", "select_ref") and field == "booking":
        if not str(trusted.get("booking_code") or "") or str(action.get("value") or "") != str(trusted["booking_code"]):
            return block("mã phiếu không khớp ủy quyền")

    if field == "pay":
        if not item or kind != "click_ref":
            return block("hành động thanh toán không hợp lệ")
        form = ctx.get("form_values") or {}
        count = int(ctx.get("submit_count") or 0)
        receipt = memory.get("_safe_browser_outcome")
        # A pending transaction's retry button is presented without the form;
        # runner clears form_values after verification. Reuse only the values
        # actually saved by the verifier, never values from a rebuilt form.
        controls = [r for r in snapshot.get("refs") or [] if r.get("region") == item.get("region") and r.get("role") in ("textbox", "combobox", "checkbox")]
        if controls and memory.get("_form_dirty"):
            return block("biểu mẫu còn chờ xác minh lại")
        if not form and count == 1 and not controls and isinstance(receipt, Mapping) and receipt.get("decision") == "RETRY_SUBMIT_ONCE":
            form = receipt
        if not isinstance(form, Mapping) or any(not _role_verified(memory, trusted, f, form.get(f)) for f in _FIELDS):
            return block("biểu mẫu chưa đủ dữ kiện đúng vai trò đã xác thực")
        # Thu ngân giữ dấu aria-invalid của phản hồi trước tới khi nhận lần gửi form đã sửa.
        repair = count == 1 and ctx.get("last_submit_decision") == "FIX_FORM_AND_RESUBMIT"
        if not repair and any(r.get("aria_invalid") for r in snapshot.get("refs") or []):
            return block("biểu mẫu còn trường không hợp lệ")
        for ref in snapshot.get("refs") or []:
            name = normalize_dom_text(ref.get("name"))
            if ref.get("role") == "checkbox" and "cam kết" in name and not form.get("return_pledge"):
                return block("chưa xác nhận cam kết")
            if ref.get("role") == "combobox" and "nguồn ví" in name and not form.get("wallet_source"):
                return block("chưa chọn nguồn ví")
        if count:
            if not isinstance(receipt, Mapping) or count != 1 or receipt.get("submit_count") != count:
                return block("chưa có đối soát an toàn cho lần gửi lại")
            if receipt.get("decision") not in ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT") or ctx.get("last_submit_decision") != receipt.get("decision"):
                return block("kết quả đối soát không cho phép gửi lại")
            if str(receipt.get("booking_code") or "") != str(trusted.get("booking_code") or ""):
                return block("đối soát thuộc giao dịch khác")
            if any(not values_match(form.get(f), receipt.get(f)) for f in _FIELDS):
                return block("biểu mẫu khác dữ kiện đã đối soát")
    return {"verdict": "ALLOW", "reason": "đã qua kiểm tra an toàn"}
