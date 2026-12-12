"""First-run onboarding gate and the canonical 8-item menu."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from paths import ASSETS_DIR, REFERENCES_DIR, onboarding_path, state_dir, write_json

MENU_VERSION = 4
MENU_PATH = REFERENCES_DIR / "menu.md"


class EntryError(RuntimeError):
    pass


def skill_version() -> str:
    try:
        return (ASSETS_DIR.parent / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


def menu_text() -> str:
    try:
        return MENU_PATH.read_text(encoding="utf-8").strip() + "\n"
    except OSError as exc:
        raise EntryError("菜单文件缺失：%s" % exc) from exc


def _read_state(workspace: Path) -> Optional[Dict[str, Any]]:
    path = onboarding_path(workspace)
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return None
        if data.get("schema_version") != 1:
            return None
        if int(data.get("menu_version") or 0) != MENU_VERSION:
            return None
        if not str(data.get("seen_at") or ""):
            return None
        return data
    except (OSError, ValueError, TypeError):
        return None


def is_onboarded(workspace: Path) -> bool:
    return _read_state(workspace) is not None


def needs_choice(workspace: Path) -> bool:
    """True only when the menu was shown but the user has not chosen yet."""
    state = _read_state(workspace)
    return bool(state and state.get("awaiting_choice"))


def mark_seen(workspace: Path, awaiting_choice: bool = False) -> bool:
    try:
        state_dir(workspace).mkdir(parents=True, exist_ok=True)
        from models import now_iso

        existing = _read_state(workspace) or {}
        choice = existing.get("choice")
        # Re-running --mark-only must not undo an already recorded choice.
        if awaiting_choice and isinstance(choice, int) and 1 <= choice <= 8:
            awaiting_choice = False
        data: Dict[str, Any] = {
            "schema_version": 1,
            "menu_version": MENU_VERSION,
            "seen_at": str(existing.get("seen_at") or now_iso()),
            "awaiting_choice": bool(awaiting_choice),
        }
        if isinstance(choice, int) and 1 <= choice <= 8:
            data["choice"] = choice
        if existing.get("chosen_at"):
            data["chosen_at"] = existing["chosen_at"]
        write_json(onboarding_path(workspace), data)
        return True
    except OSError:
        return False


def choose(workspace: Path, choice: int) -> Dict[str, Any]:
    """Record the user's numbered selection; it does not run anything."""
    try:
        number = int(choice)
    except (TypeError, ValueError) as exc:
        raise EntryError("菜单编号必须是 1–8") from exc
    if number < 1 or number > 8:
        raise EntryError("菜单编号必须是 1–8")
    try:
        state_dir(workspace).mkdir(parents=True, exist_ok=True)
        from models import now_iso

        existing = _read_state(workspace) or {}
        seen_at = str(existing.get("seen_at") or now_iso())
        chosen_at = now_iso()
        write_json(
            onboarding_path(workspace),
            {
                "schema_version": 1,
                "menu_version": MENU_VERSION,
                "seen_at": seen_at,
                "awaiting_choice": False,
                "choice": number,
                "chosen_at": chosen_at,
            },
        )
        return {
            "ok": True,
            "status": "chosen",
            "choice": number,
            "awaiting_choice": False,
            "chosen_at": chosen_at,
        }
    except OSError as exc:
        raise EntryError("无法写入 onboarding 状态：%s" % exc) from exc


def show(
    workspace: Path,
    as_json: bool = False,
    mark: bool = True,
    create: bool = True,
    quiet: bool = False,
    awaiting_choice: bool = False,
    must_stop: bool = False,
) -> Dict[str, Any]:
    text = menu_text()
    if create:
        try:
            workspace.mkdir(parents=True, exist_ok=True)
        except OSError:
            create = False
    marked = False
    if mark and create:
        marked = mark_seen(workspace, awaiting_choice=awaiting_choice)
    result = {
        "ok": True,
        "status": "onboarding",
        "generated": False,
        "menu_version": MENU_VERSION,
        "menu": text,
        "marked": marked,
        "awaiting_choice": needs_choice(workspace) if create else bool(awaiting_choice),
        "next": "回 1 生成今日日报；回 3 加关注；回 8 展开全部设置。",
    }
    if must_stop:
        result["must_stop"] = True
        result["forbidden"] = ["run", "edit", "doctor"]
    if quiet:
        result.pop("menu", None)
        return result
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(text, end="")
    return result


def gate(workspace: Path, force: bool = False, as_json: bool = False, create: bool = True) -> bool:
    """Return True only when run may proceed.

    A new workspace must be shown the menu. After the agent uses
    ``--mark-only``, the state is explicitly ``awaiting_choice``; ``run`` must
    not turn that partial onboarding into a report before the user replies.
    """
    onboarded = is_onboarded(workspace)
    if force and (onboarded or os.environ.get("NEWS_SUMMARY_ALLOW_FORCE") == "1"):
        return True
    if not onboarded:
        show(workspace, as_json=as_json, mark=False, create=create, must_stop=True)
        return False
    if needs_choice(workspace):
        if as_json:
            print(
                json.dumps(
                    {
                        "ok": True,
                        "status": "awaiting_choice",
                        "generated": False,
                        "awaiting_choice": True,
                        "must_stop": True,
                        "forbidden": ["run", "edit", "doctor"],
                        "next": "先回复 1–8 选择菜单项；确认选择后再生成。",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print("请先回复 1–8 选择菜单项；确认选择后再生成。")
        return False
    return True
