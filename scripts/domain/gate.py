"""菜单门禁：mark / choose / gate 决策（纯函数，时间由调用方传入）。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from domain import config_rules as rules
from domain.errors import GateError


def gate_epoch(config: Dict[str, Any]) -> str:
    onboarding = config.get("onboarding") or {}
    if onboarding.get("awaiting_choice") and onboarding.get("awaiting_since"):
        return str(onboarding["awaiting_since"])
    return str(onboarding.get("chosen_at") or onboarding.get("awaiting_since") or onboarding.get("seen_at") or "")


def now_ts_of(clock: Any) -> Optional[float]:
    """把 Clock 端口换算成 epoch 秒（needs_choice 的判定基准）。"""
    now = getattr(clock, "now", None)
    if callable(now):
        try:
            return float(now().timestamp())
        except Exception:
            return None
    return None


def decide(config: Dict[str, Any], *, mark_only: bool = False, chosen: Optional[int] = None, force: bool = False, now: Optional[str] = None, now_ts: Optional[float] = None) -> Dict[str, Any]:
    """返回 dict：{onboarding, needs_choice, ready, blocked, action}。

    - mark_only：重新武装（每次开场都拦截）。
    - chosen：记录选择并解除拦截。
    - force：跳过门禁，但不改变已武装状态。
    """
    if mark_only:
        if chosen is not None:
            raise GateError("--mark-only 与 --choose 不能同时使用", code="E_USAGE")
        rules.mark_seen(config, awaiting_choice=True, now=now)
        return {"action": "marked", "needs_choice": True, "armed": True, "ready": False, "blocked": False}
    if chosen is not None:
        rules.choose(config, chosen, now=now)
        return {"action": "chosen", "choice": config["onboarding"]["choice"], "needs_choice": False, "armed": False, "ready": True, "blocked": False}
    onboarded = rules.is_onboarded(config)
    waiting = rules.needs_choice(config, now_ts=now_ts)
    blocked = (not onboarded or waiting) and not force
    reason = "first-run" if not onboarded else ("awaiting_choice" if waiting else "")
    return {
        "action": "blocked" if blocked else "pass",
        "onboarded": onboarded,
        "needs_choice": waiting,
        "armed": (not onboarded) or waiting,
        "ready": not blocked,
        "blocked": blocked,
        "reason": reason,
    }


def require_pass(config: Dict[str, Any], *, force: bool = False, now_ts: Optional[float] = None) -> Dict[str, Any]:
    decision = decide(config, force=force, now_ts=now_ts)
    if decision.get("blocked"):
        if decision.get("reason") == "first-run":
            raise GateError("还没有展示并选择菜单 1–8：先调用 `menu` 展示，再调用 `menu --choose N`（或带 --force 跳过）", must_stop=True)
        raise GateError("菜单已展示但尚未选择 1–8：先调用 `menu --choose N`，或带 --force 跳过", must_stop=True)
    return decision


def update_after_fetch(config: Dict[str, Any], touched: bool, now: Optional[str] = None) -> bool:
    """v7 兼容：确认已进场后，首次成功抓取会关闭等待态。

    仅保留给 v7 行为契约测试，生产路径不再调用。
    """
    onboarding = config.get("onboarding") or {}
    changed = False
    if touched:
        if onboarding.get("awaiting_choice"):
            onboarding["awaiting_choice"] = False
            onboarding["awaiting_since"] = ""
            changed = True
        if not onboarding.get("seen_at"):
            onboarding["seen_at"] = str(now or "")
            changed = True
    return changed