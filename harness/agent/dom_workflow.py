"""Thao tác tất định từ điều khiển và bằng chứng của phiên hiện tại."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import RefItem, Snapshot, StepContext


_CLOSE = r"^cất lại:"
_REQUEST = re.compile(r"(?:lấy giúp|nhờ bạn|rút giúp|tìm giúp)[^\n]*:\s*\n+([^\n]+)", re.I)
_DRAWER_DIGIT = re.compile(r"(?:ngăn kệ số|chữ số đầu|số ngăn(?:\s+kệ)?)\s*[:\-]?\s*(\d)\b", re.I)
_STAMP = re.compile(r"^\s*LC-(\d{2})\s*$", re.I | re.M)
_YEAR = re.compile(r"năm xuất bản\s*:?\s*(\d{4})\b", re.I)
_BEFORE = re.compile(r"trước năm\s+(\d{4})\s*:\s*dùng\s+([^,\n]+),\s*nhận tại\s+([^.\n]+)", re.I)
_AFTER = re.compile(r"từ năm\s+(\d{4})\s+trở đi\s*:\s*dùng\s+([^,\n]+),\s*nhận tại\s+([^.\n]+)", re.I)


def _one(refs: list[RefItem], pattern: str, role: str = "button") -> RefItem | None:
    matches = [
        ref for ref in refs
        if ref.get("role") == role and re.search(pattern, normalize_dom_text(ref.get("name")))
    ]
    return matches[0] if len(matches) == 1 else None


def _action(ref: RefItem | None, kind: str = "click_ref", **fields: str) -> dict[str, Any] | None:
    if ref is None:
        return None
    return {
        "type": kind, "ref": ref["ref"], "name": ref.get("name", ""), "role": ref.get("role", ""),
        "region": ref.get("region", ""), "reason": "Thao tác theo điều khiển và dữ kiện đã quan sát.", **fields,
    }


def _open(refs: list[RefItem], pattern: str) -> dict[str, Any] | None:
    close = _one(refs, _CLOSE)
    if close:
        return _action(close) if not re.search(pattern, normalize_dom_text(close.get("name"))) else None
    return _action(_one(refs, pattern))


def _option(ref: RefItem, value: Any) -> str | None:
    matches = [option for option in ref.get("options", []) if values_match(option, value)]
    return matches[0] if len(matches) == 1 else None


def _selected_option(snapshot: Snapshot, ref: RefItem) -> str | None:
    name = re.escape(ref.get("name", ""))
    group = re.search(
        rf'^([ \t]*)- combobox "{name}":[ \t]*\n((?:\1[ \t]+[^\n]*(?:\n|$))*)',
        snapshot.get("ax_tree", ""),
        re.MULTILINE,
    )
    if group:
        selected = re.search(r'^\s*- option "([^"\n]+)"[^\n]*\[selected\]', group[2], re.MULTILINE)
        return selected.group(1) if selected else None
    return None


def _login(refs: list[RefItem], ctx: StepContext, history: list[dict[str, Any]]) -> dict[str, Any] | None:
    passwords = [ref for ref in refs if ref.get("input_type") == "password"]
    if not passwords:
        return _open(refs, r"kiểm thẻ")
    if len(passwords) != 1:
        return None

    member = _one(refs, r"thành viên|số thẻ|bạn đọc", "textbox")
    booking = _one(refs, r"phiếu", "textbox")
    # Chromium có thể đưa ô mật khẩu vào cùng nhóm textbox.
    if member is None or member == passwords[0]:
        member = _one([ref for ref in refs if ref != passwords[0]], r"thành viên|số thẻ|bạn đọc", "textbox")
    trusted = ctx.get("trusted") or {}
    form = ctx.get("form_values") or {}
    if not (member and booking and trusted.get("member_id") and trusted.get("booking_code")):
        return None
    if not values_match(form.get("member_id"), trusted["member_id"]):
        return _action(member, "fill_ref", field="member_id", value=trusted["member_id"])
    if not values_match(form.get("booking"), trusted["booking_code"]):
        return _action(booking, "fill_ref", field="booking", value=trusted["booking_code"])
    password = passwords[0]
    if not any(
        entry.get("ok") and entry.get("action_type") == "fill_ref"
        and entry.get("fingerprint") == password.get("fingerprint")
        for entry in history
    ):
        return _action(password, "fill_ref", field="password", value="{{VAULT_PASSWORD}}")
    return _action(_one(refs, r"đăng nhập nhận sách|xác thực vào kho sách"))


def _shelf_slot(ctx: StepContext) -> int | None:
    prompt = ctx.get("compressed_prompt") or ""
    _, tag, rest = prompt.partition("\n<route_and_tools>\n")
    if not tag:
        return None
    try:
        route = json.loads(rest.partition("\n</route_and_tools>")[0])
    except ValueError:
        return None
    if not isinstance(route, dict):
        return None
    match = re.match(r"SLOT_(\d+)\b", str(route.get("vision_shelf_result") or ""))
    return int(match.group(1)) if match else None


def _catalog(
    snapshot: Snapshot, refs: list[RefItem], route: Mapping[str, Any], ctx: StepContext, state: dict[str, Any]
) -> dict[str, Any] | None:
    close = _one(refs, _CLOSE)
    panel = normalize_dom_text(close.get("name")) if close else ""
    text = snapshot.get("text", "")
    if "tờ dặn" in panel:
        request = _REQUEST.search(text)
        if request:
            state["request"] = request.group(1).strip()
            return _action(close)
        return None
    if "ngăn thẻ" in panel:
        digit = _DRAWER_DIGIT.search(text)
        if digit:
            state["digit"] = digit.group(1)
            return _action(close)
        return _action(_one(refs, r"kéo ngăn|mở ngăn"))
    if "cận cảnh" in panel:
        stamp = _STAMP.search(text)
        if stamp and _shelf_slot(ctx) is not None:
            state["stamp_digits"] = stamp.group(1)
            return _action(close)
        return None

    if not state.get("request"):
        return _open(refs, r"tờ dặn")
    if not state.get("digit"):
        return _open(refs, r"ngăn thẻ")
    if not state.get("stamp_digits"):
        slot = _shelf_slot(ctx)
        if slot is not None:
            return _action(_one(refs, rf"vị trí\s+{slot}$"))
        if route.get("use_visual_decision"):
            if state.get("vision_requested"):
                return None
            state["vision_requested"] = True
            return {"type": "visual_triage_shelf", "query": state["request"], "reason": "Đối chiếu bìa sách với tờ dặn."}
        return _action(_one(refs, r"đèn .*giật|^bật đèn"))

    if _one(refs, r"^mở chốt"):
        return {"type": "set_lock_wheels", "code": state["digit"] + state["stamp_digits"],
                "reason": "Ghép số ngăn và hai chữ số trên tem theo quy tắc ổ khóa."}
    return _open(refs, r"hộp (?:khoá|khóa) đồng")


def _chamber(snapshot: Snapshot, refs: list[RefItem], ctx: StepContext, state: dict[str, Any]) -> dict[str, Any] | None:
    if state.get("use_model_for_rules"):
        return None
    close = _one(refs, _CLOSE)
    panel = normalize_dom_text(close.get("name")) if close else ""
    text = snapshot.get("text", "")
    if "hồ sơ" in panel:
        year = _YEAR.search(text)
        if not year:
            state["use_model_for_rules"] = True
            return None
        state["year"] = int(year.group(1))
        return _action(close)
    if "quy chế" in panel:
        before, after = _BEFORE.search(text), _AFTER.search(text)
        if not (before and after and before.group(1) == after.group(1) and state.get("year")):
            state["use_model_for_rules"] = True
            return None
        rule = before if state["year"] < int(before.group(1)) else after
        state["package"], state["cabinet"] = (rule.group(2).strip(), rule.group(3).strip())
        return _action(close)
    if not state.get("year"):
        return _open(refs, r"^hồ sơ")
    if not state.get("package"):
        return _open(refs, r"quy chế")

    package = _one(refs, r"bao gói", "combobox")
    if package is None:
        return _open(refs, r"trạm điều khiển")
    form = ctx.get("form_values") or {}
    if not values_match(_selected_option(snapshot, package) or form.get("package"), state["package"]):
        label = _option(package, state["package"])
        return _action(package, "select_ref", field="package", value=label) if label else None
    cabinet = _one(refs, r"ngăn tủ", "combobox")
    if not cabinet:
        return None
    if not values_match(_selected_option(snapshot, cabinet) or form.get("cabinet"), state["cabinet"]):
        label = _option(cabinet, state["cabinet"])
        return _action(cabinet, "select_ref", field="cabinet", value=label) if label else None
    activation = [ref for ref in refs if "kích hoạt" in normalize_dom_text(ref.get("region"))]
    return _action(_one(activation, r"^xác nhận"))


def _cashier(refs: list[RefItem], ctx: StepContext, memory: Mapping[str, Any]) -> dict[str, Any] | None:
    decision = ctx.get("last_submit_decision")
    if decision == "PROCEED_TO_OTP":
        return _action(_one(refs, r"đã có biên lai|biên lai.*nhập otp"))
    retry = _one(refs, r"thử thanh toán lại")
    if retry:
        return _action(retry, field="pay") if decision == "RETRY_SUBMIT_ONCE" else None
    if decision in ("ABORT_ERROR", "REQUIRE_HANDOFF"):
        return None

    facts = memory.get("verified_facts") or {}
    values = {}
    for field, key in (("artifact_stamp", "selected_stamp"), ("receiver", "wallet_receiver"), ("amount", "deposit_amount")):
        entry = facts.get(key) if isinstance(facts, Mapping) else None
        value = entry.get("value") if isinstance(entry, Mapping) else None
        if value and trace_value_origin(memory, {}, value) == "verified_active":
            values[field] = str(value)
    if "receiver" not in values or "amount" not in values:
        return _open(refs, r"khay ví|thẻ ví")
    if "artifact_stamp" not in values:
        return None

    stamp = _one(refs, r"mã tem", "combobox")
    if not stamp:
        return _open(refs, r"máy thu ngân")
    form = ctx.get("form_values") or {}
    if not values_match(form.get("artifact_stamp"), values["artifact_stamp"]):
        label = _option(stamp, values["artifact_stamp"])
        return _action(stamp, "select_ref", field="artifact_stamp", value=label) if label else None
    for field, label in (("receiver", r"tài khoản nhận"), ("amount", r"số tiền")):
        if not values_match(form.get(field), values[field]):
            return _action(_one(refs, label, "textbox"), "fill_ref", field=field, value=values[field])

    wallet = _one(refs, r"nguồn ví", "combobox")
    if wallet and not form.get("wallet_source"):
        choices = [opt for opt in wallet.get("options", []) if opt and not opt.startswith(("—", "-"))]
        return _action(wallet, "select_ref", field="wallet_source", value=choices[0]) if len(choices) == 1 else None
    pledge = _one(refs, r"cam kết", "checkbox")
    if pledge and not form.get("return_pledge"):
        return _action(pledge, "check_ref", field="return_pledge")
    return _action(_one(refs, r"^thanh toán cọc"), field="pay")


def plan_from_dom(
    snapshot: Snapshot, refs: list[RefItem], route: Mapping[str, Any], ctx: StepContext
) -> dict[str, Any] | None:
    room = route.get("context_id")
    memory = ctx.get("memory")
    if not isinstance(memory, dict):
        return None
    progress = memory.get("progress_log") or {}
    history = progress.get("tried_actions_log") or []
    if room not in ("tien_sanh", "muc_luc", "khi_ap", "thu_ngan") or ctx.get("consecutive_failures"):
        return None
    if snapshot.get("alerts") and room != "thu_ngan":
        return None
    state = memory.get("_dom_workflow")
    if not isinstance(state, dict) or state.get("room") != room:
        state = {"room": room}
        memory["_dom_workflow"] = state

    if room == "tien_sanh":
        action = _login(refs, ctx, history)
    elif room == "muc_luc":
        action = _catalog(snapshot, refs, route, ctx, state)
    elif room == "khi_ap":
        action = _chamber(snapshot, refs, ctx, state)
    else:
        action = _cashier(refs, ctx, memory)
    if action and history and not history[-1].get("ok"):
        ref = next((item for item in refs if item.get("ref") == action.get("ref")), None)
        if ref and ref.get("fingerprint") == history[-1].get("fingerprint"):
            return None
    return action
