import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

import config as config_mod
import paths

MENU_VERSION = 1
FORCE_ENV = "DAILYBRIEF_ALLOW_FORCE"

class EntryError(RuntimeError):
    pass

def menu_path(base: Optional[Path] = None) -> Path:
    return paths.references_dir(base) / "menu.md"

def menu_text(base: Optional[Path] = None) -> str:
    path = menu_path(base)
    try:
        return path.read_text(encoding="utf-8").strip() + "\n"
    except OSError as exc:
        raise EntryError("菜单文件缺失：%s" % path) from exc

def _save(config: Dict[str, Any], base: Optional[Path]) -> None:
    try:
        config_mod.save_config(config, base)
    except OSError as exc:
        raise EntryError("无法写入 config.json：%s" % exc) from exc

def mark_only(base: Optional[Path] = None, awaiting_choice: bool = True) -> Dict[str, Any]:
    config = config_mod.load_config(base)
    config_mod.mark_seen(config, awaiting_choice=awaiting_choice, menu_version=MENU_VERSION)
    _save(config, base)
    return {
        "ok": True,
        "status": "awaiting_choice" if config_mod.needs_choice(config) else "seen",
        "menu_version": MENU_VERSION,
        "awaiting_choice": config_mod.needs_choice(config),
        "choice": (config.get("onboarding") or {}).get("choice"),
    }

def choose(base: Optional[Path] = None, choice: Any = None) -> Dict[str, Any]:
    config = config_mod.load_config(base)
    config_mod.choose(config, choice, menu_version=MENU_VERSION)
    _save(config, base)
    return {
        "ok": True,
        "status": "chosen",
        "choice": int((config.get("onboarding") or {}).get("choice") or 0),
        "awaiting_choice": False,
    }

def menu_payload(base: Optional[Path] = None, text: str = "") -> Dict[str, Any]:
    return {
        "ok": True,
        "status": "onboarding",
        "must_stop": True,
        "menu_version": MENU_VERSION,
        "menu": text if text else menu_text(base),
        "forbidden": ["fetch", "build", "run", "search"],
        "next": "先回复 1–8 选择菜单项；确认后再执行。",
    }

def gate(base: Optional[Path] = None, force: bool = False) -> Dict[str, Any]:
    config = config_mod.load_config(base)
    onboarded = config_mod.is_onboarded(config)
    if force and (onboarded or os.environ.get(FORCE_ENV) == "1"):
        return {"ok": True, "status": "forced", "must_stop": False}
    if not onboarded:
        payload = menu_payload(base)
        payload["reason"] = "first-run"
        return payload
    if config_mod.needs_choice(config):
        return {
            "ok": True,
            "status": "awaiting_choice",
            "must_stop": True,
            "awaiting_choice": True,
            "forbidden": ["fetch", "build", "run", "search"],
            "next": "请先回复 1–8 选择菜单项；确认后再执行。",
        }
    return {"ok": True, "status": "ready", "must_stop": False}

def emit(decision: Dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(decision, ensure_ascii=False, indent=2))
        return
    if decision.get("status") == "onboarding" and decision.get("menu"):
        print(decision["menu"], end="")
        return
    print(str(decision.get("next") or "请先完成菜单选择。"))
