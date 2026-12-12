"""Write the single-file HTML and its daily archive."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from models import Delivery, now_iso
from paths import archive_path, atomic_write_text, entry_path, logs_dir

SIZE_LIMITS = {"economy": 2 * 1024 * 1024, "standard": 3 * 1024 * 1024, "hd": 5 * 1024 * 1024}
HARD_LIMIT = 5 * 1024 * 1024


class DeliveryError(RuntimeError):
    pass


def deliver_html(
    html: str,
    workspace: Path,
    config: Dict[str, Any],
    date: str,
    out: Optional[str] = None,
    overwrite_archive: bool = True,
    degraded_for_size: bool = False,
) -> Delivery:
    raw = html.encode("utf-8")
    size = len(raw)
    tier = str((config.get("content") or {}).get("size_tier", "standard"))
    limit = min(SIZE_LIMITS.get(tier, HARD_LIMIT), HARD_LIMIT)
    tier_label = {"economy": "省流量", "standard": "标准", "hd": "清晰"}.get(tier, tier)
    if size > limit:
        raise DeliveryError(
            "页面 %.1f MB，超过%s档位上限 %.0f MB；请减少条数或关闭图片。"
            % (size / 1024 / 1024, tier_label, limit / 1024 / 1024)
        )
    target = entry_path(workspace, out)
    archive = archive_path(workspace, date, out)
    try:
        atomic_write_text(target, html)
    except OSError:
        # Skill directory may be read-only: fall back to the workspace result dir.
        fallback = workspace / "result"
        target = fallback / "信息总结.html"
        archive = fallback / "归档" / ("信息总结-%s.html" % date)
        atomic_write_text(target, html)
    archive_written = False
    archive_skipped = ""
    if overwrite_archive or not archive.exists():
        try:
            atomic_write_text(archive, html)
            archive_written = True
        except OSError:
            pass
    else:
        archive_skipped = "no-new-items"
    manifest = {
        "generated_at": now_iso(),
        "entry": str(target),
        "archive": str(archive),
        "size_bytes": size,
        "size_mb": round(size / 1024 / 1024, 2),
        "tier": tier,
        "limit_bytes": limit,
        "archive_written": archive_written,
        "archive_skipped": archive_skipped,
        "degraded_for_size": bool(degraded_for_size),
    }
    try:
        manifest_dir = logs_dir(workspace)
        manifest_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = manifest_dir / ("delivery-%s.json" % now_iso().replace(":", "").replace("+", "_"))
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return Delivery(str(target), str(archive), size, tier, manifest)


def list_reports(workspace: Path, out: Optional[str] = None) -> List[Path]:
    from paths import output_root

    folder = output_root(workspace, out) / "归档"
    if not folder.exists():
        return []
    return sorted(folder.glob("信息总结-*.html"), reverse=True)
