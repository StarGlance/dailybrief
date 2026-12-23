"""inspect 用例：只读查询状态、配置、名单、分区、定时与日期清单。"""
from __future__ import annotations

import re
import shlex
from typing import Any, Dict, List, Optional

from domain import config_rules as config_mod
from domain import errors
from domain.config_rules import person_identity_of
from domain.identity import SOURCE_LABELS, SOURCE_ORDER
from shared import constants as limits
from shared import paths
from shared.time import shift_date

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _python_cmd() -> str:
    import sys

    return "python" if sys.platform == "win32" else "python3"


def status_payload(repo: Any) -> Dict[str, Any]:
    config = repo.load()
    state = repo.read_state()
    snapshots = repo.scan_snapshots()
    dates = sorted({row["date"] for row in snapshots})
    issues = repo.issue_files()
    pages = [row[2] for row in issues[-3:]]
    return {
        "ok": True,
        "version": paths.version(repo.base),
        "last_fetch_at": state.get("last_fetch_at") or "",
        "snapshots": len(snapshots),
        "dates": dates,
        "people": len(config.get("people") or []),
        "zones": len(config.get("zones") or []),
        "pages": pages,
        "onboarding": config.get("onboarding") or {},
    }


def config_payload(repo: Any) -> Dict[str, Any]:
    return {"ok": True, "config": repo.load()}


def people_payload(repo: Any) -> Dict[str, Any]:
    config = repo.load()
    rows: List[Dict[str, Any]] = []
    for index, person in enumerate(config.get("people") or [], 1):
        rows.append(
            {
                "index": index,
                "identity": person_identity_of(person),
                "platform": str(person.get("platform") or ""),
                "name": str(person.get("name") or ""),
                "enabled": bool(person.get("enabled", True)),
                "uid": str(person.get("uid") or ""),
                "url": str(person.get("url") or ""),
            }
        )
    return {"ok": True, "count": len(rows), "people": rows}


def zones_payload(repo: Any) -> Dict[str, Any]:
    config = repo.load()
    names = {person_identity_of(person): str(person.get("name") or "") for person in config.get("people") or []}
    rows: List[Dict[str, Any]] = []
    for zone in config.get("zones") or []:
        members = list(zone.get("members") or [])
        rows.append(
            {
                "name": str(zone.get("name") or ""),
                "identities": members,
                "members": [names.get(identity) or identity for identity in members],
            }
        )
    return {"ok": True, "count": len(rows), "zones": rows}


def _schedule_commands(when: str, root: str, py: str):
    hour, minute = [int(part) for part in when.split(":")]
    cron = "%d %d * * * cd %s && %s scripts/cli.py run" % (minute, hour, shlex.quote(root), py)
    schtasks = 'schtasks /Create /SC DAILY /ST %s /TN "DailyBrief" /TR "cmd /c cd /d \\"%s\\" && \\"%s\\" scripts\\cli.py run" /F' % (when, root, py)
    warnings = []
    if any(ch.isspace() for ch in root):
        warnings.append("安装路径含空格：cron 已加引号；Windows schtasks 已用 cmd /c 与绝对工作目录，如仍失败请改用短路径或手工调整")
    return when, cron, schtasks, warnings


def schedule_payload(repo: Any) -> Dict[str, Any]:
    config = repo.load()
    when = str((config.get("settings") or {}).get(config_mod.SETTING_TIME) or "08:00")
    when, cron, schtasks, warnings = _schedule_commands(when, str(repo.base), _python_cmd())
    return {
        "ok": True,
        "time": when,
        "cron": cron,
        "schtasks": schtasks,
        "warnings": warnings,
        "auto_install": False,
    }


def inventory(repo: Any, *, days: Optional[int] = None, month: Optional[str] = None, today: str) -> Dict[str, Any]:
    if days is not None and month is not None:
        raise errors.UsageError("--days 与 --month 不能同时使用")
    if days is not None and int(days) < 1:
        raise errors.UsageError("--days 必须是正整数")
    if month is not None and not MONTH_RE.match(str(month)):
        raise errors.UsageError("--month 格式应为 YYYY-MM")
    config = repo.load()
    retention = int((config.get("settings") or {}).get(config_mod.SETTING_RETENTION, limits.RETENTION_DAYS))
    rows = repo.scan_snapshots()
    if month is not None:
        selected = [row for row in rows if row["date"].startswith(month + "-")]
        label = str(month)
    elif days is not None:
        cutoff = shift_date(today, -(int(days) - 1))
        selected = [row for row in rows if row["date"] >= cutoff]
        label = "近 %d 天" % int(days)
    else:
        label = today[:7]
        selected = [row for row in rows if row["date"].startswith(label + "-")]
    cache: Dict[Any, Any] = {}
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for row in selected:
        by_date.setdefault(row["date"], []).append(row)
    out: List[Dict[str, Any]] = []
    for date_str in sorted(by_date, reverse=True):
        latest: Dict[tuple, Dict[str, Any]] = {}
        for row in by_date[date_str]:
            key = (row["source"], row["key"])
            current = latest.get(key)
            if current is None or str(row["sequence"]) >= str(current["sequence"]):
                latest[key] = row
        ordered = sorted(latest.values(), key=lambda row: (SOURCE_ORDER.index(row["source"]) if row["source"] in SOURCE_ORDER else 99, row["key"]))
        total_items = 0
        sources: List[str] = []
        names: List[str] = []
        for row in ordered:
            try:
                snap = repo.load_snapshot(row["path"], cache=cache)
            except Exception:
                snap = {}
            total_items += len(snap.get("items") or [])
            label_src = SOURCE_LABELS.get(row["source"], row["source"])
            if label_src not in sources:
                sources.append(label_src)
            subject_name = str(snap.get("subject_name") or row.get("subject_name") or row.get("key") or "")
            if subject_name:
                names.append(subject_name)
        out.append({"date": date_str, "items": total_items, "subjects": len(latest), "sources": sources, "names": names})
    return {
        "ok": True,
        "label": label,
        "days": len(out),
        "items": sum(row["items"] for row in out),
        "retention_days": retention,
        "rows": out,
    }