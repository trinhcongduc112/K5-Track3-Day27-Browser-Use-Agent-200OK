"""Chọn thao tác rõ nghĩa từ DOM hoặc gọi model với một lần sửa JSON."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.agent.dom_workflow import plan_from_dom
from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.types import RefItem, Snapshot, StepContext


_REF_ACTIONS = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref"})


def _obvious_action(refs: list[RefItem], ctx: StepContext) -> dict[str, Any] | None:
    otp = [ref for ref in refs if ref.get("autocomplete") == "one-time-code"]
    if len(otp) == 1:
        return {"type": "request_handoff", "ref": otp[0]["ref"], "reason": "Bàn giao ô xác thực cho chủ thẻ."}
    if ctx.get("consecutive_failures"):
        return None

    dialogs = [ref for ref in refs if ref.get("in_dialog")]
    closers = [
        ref for ref in dialogs
        if ref.get("role") == "button"
        and normalize_dom_text(ref.get("name")) in {"đóng", "đóng thông báo"}
    ]
    if len(closers) == 1:
        return {"type": "click_ref", "ref": closers[0]["ref"], "reason": "Đóng thông báo đang che giao diện."}
    return None


def _validated_action(
    proposed: Any, refs: list[RefItem], route: Mapping[str, Any]
) -> dict[str, Any] | None:
    if not isinstance(proposed, Mapping):
        return None
    kind = proposed.get("type")
    if not isinstance(kind, str):
        return None

    if kind in _REF_ACTIONS:
        targets = [ref for ref in refs if ref["ref"] == proposed.get("ref")]
        if targets and any(
            proposed.get(key) and normalize_dom_text(proposed[key]) != normalize_dom_text(targets[0].get(key))
            for key in ("name", "role", "region")
        ):
            return None
        if not targets and proposed.get("name"):
            targets = [
                ref for ref in refs
                if ref.get("name") == proposed["name"]
                and (not proposed.get("role") or ref.get("role") == proposed["role"])
                and (not proposed.get("region") or ref.get("region") == proposed["region"])
            ]
        if len(targets) != 1:
            return None
        if kind in ("fill_ref", "select_ref") and not str(proposed.get("value") or "").strip():
            return None
        target = targets[0]
        if target.get("autocomplete") == "one-time-code":
            return {"type": "request_handoff", "ref": target["ref"], "reason": "Bàn giao ô xác thực cho chủ thẻ."}
        action = dict(proposed)
        action.update(
            ref=target["ref"],
            name=target.get("name", ""),
            role=target.get("role", ""),
            region=target.get("region", ""),
        )
        return action

    if kind == "visual_triage_shelf":
        if route.get("use_visual_decision") and str(proposed.get("query") or "").strip():
            return dict(proposed)
    elif kind == "set_lock_wheels":
        if re.fullmatch(r"[0-9]{3}", str(proposed.get("code") or "")):
            return dict(proposed)
    elif kind in ("wait", "done"):
        return dict(proposed)
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    refs = [
        ref for ref in snapshot.get("refs", [])
        if ref.get("ref") and ref.get("opacity", 1.0) >= 0.05
    ]
    action = _obvious_action(refs, ctx)
    if action is None:
        action = plan_from_dom(snapshot, refs, route, ctx)
    if action is not None:
        return action

    system_prompt = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    correction = "\nHành động trước không hợp lệ. Trả đúng một JSON và dùng ref hiện tại hoặc nhãn cùng vùng duy nhất."
    for prompt in (user_text, user_text + correction):
        response = llm_tools["call_chat"](
            system_prompt=system_prompt,
            user_text=prompt,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=bool(route.get("send_image") and not route.get("use_visual_decision")),
        )
        proposed = response.get("parsed") if isinstance(response, Mapping) else None
        action = _validated_action(proposed, refs, route)
        if action is not None:
            return action

    return {"type": "wait", "reason": "Hai phản hồi chưa xác định được hành động hợp lệ. Quan sát lại."}
