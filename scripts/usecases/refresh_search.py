"""search 用例：生成 result/全库搜索.html（单文件，逐字节比较，变化才原子写）。"""
from __future__ import annotations

from contextlib import nullcontext
from typing import Any, Dict, Optional

from domain import errors
from domain import gate as gate_rules
from presentation import renderer
from shared import constants as limits
from shared import paths


def refresh_search(repo: Any, config: Optional[Dict[str, Any]] = None, days: int = limits.INDEX_MAX_DAYS, as_of: Optional[str] = None, lock: Any = None) -> Dict[str, Any]:
    if config is None:
        config = repo.load()
    template_dir = paths.template_dir(repo.base)
    for name in renderer.SEARCH_TEMPLATE_FILES:
        renderer.read_template(template_dir, name, error_cls=errors.SearchError)
    with (lock() if lock is not None else nullcontext()):
        index = renderer.build_index(config, repo, days=days, as_of=as_of)
    assets = renderer.search_assets(index, repo)
    html_text = renderer.build_search_html(index, template_dir, repo, assets, paths.version(repo.base))
    payload = renderer.BOM + html_text.encode("utf-8")
    if len(payload) > limits.PAGE_HTML_MAX_BYTES:
        raise errors.SearchError("搜索页超过体积上限")
    name = renderer.SEARCH_FILE_NAME
    target = repo.result_abs(name)
    with (lock() if lock is not None else nullcontext()):
        existing = repo.read_result(name)
        changed = existing != payload
        if changed:
            target = repo.publish_result(name, payload)
    return {
        "ok": True,
        "file": str(target),
        "name": name,
        "bytes": len(payload),
        "total": index["total"],
        "kept": index["kept"],
        "truncated": index["truncated"],
        "covers": len(assets),
        "changed": changed,
        "from": index["from"],
        "to": index["to"],
    }


def refresh_page(repo: Any, clock: Any, *, force: bool = False, config: Optional[Dict[str, Any]] = None, days: int = limits.INDEX_MAX_DAYS, lock: Any = None) -> Dict[str, Any]:
    if config is None:
        config = repo.load()
    gate_rules.require_pass(config, force=force, now_ts=gate_rules.now_ts_of(clock))
    return refresh_search(repo, config, days=days, as_of=clock.today(), lock=lock)