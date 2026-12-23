"""grab 用例：把 web.json 里的封面/头像 URL 下载并归一化到 staging，写 batch.json。"""
from __future__ import annotations

import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from domain import config_rules as config_mod
from domain import gate as gate_rules
from domain.errors import RunExpiredError, UsageError
from shared import constants as limits

_EXT_BY_MAGIC = {"jpg": "jpg", "png": "png", "webp": "webp"}


def _select_subjects(web: Dict[str, Any], subject_filter: Optional[List[str]], config: Optional[Dict[str, Any]] = None) -> List[str]:
    subjects = [row for row in web.get("subjects") or [] if row.get("status") != "error"]
    keys = [str(row.get("key") or "") for row in subjects]
    if not subject_filter:
        return keys
    chosen: List[str] = []
    for raw in subject_filter:
        raw = str(raw or "").strip()
        identity = config_mod.resolve_person_any(config, raw) if config is not None else ""
        match = [
            str(row["key"])
            for row in subjects
            if row.get("key") == raw or (identity and row.get("key") == identity) or row.get("name") == raw
        ]
        if not match:
            raise UsageError("本次 run 中没有这个关注：%s" % raw[:60])
        for key in match:
            if key not in chosen:
                chosen.append(key)
    return chosen


def _build_tasks(selected_keys: List[str], rows_by_key: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    unique_tasks: List[Dict[str, Any]] = []
    planned: List[Dict[str, Any]] = []
    index_by_key: Dict[Tuple[str, str], int] = {}
    for key in selected_keys:
        row = rows_by_key.get(key) or {}
        tasks: List[Dict[str, Any]] = []
        avatar_url = str(row.get("avatar_url") or "")
        if avatar_url:
            tasks.append({"kind": "avatar", "subject": key, "url": avatar_url, "item_id": ""})
        for raw in row.get("items") or []:
            cover_url = str((raw or {}).get("cover") or "")
            if cover_url:
                tasks.append({"kind": "cover", "subject": key, "url": cover_url, "item_id": str((raw or {}).get("id") or "")})
        for task in tasks:
            dedup_key = (task["url"], task["kind"])
            unique_idx = index_by_key.get(dedup_key)
            if unique_idx is None:
                unique_idx = len(unique_tasks)
                index_by_key[dedup_key] = unique_idx
                unique_tasks.append(task)
            planned.append(dict(task, unique_idx=unique_idx))
    return unique_tasks, planned


def grab_media(
    repo: Any,
    staging: Any,
    config: Dict[str, Any],
    clock: Any,
    http: Any,
    media: Any,
    run_id: str,
    *,
    limit: Optional[int] = None,
    subject_filter: Optional[List[str]] = None,
    force: bool = False,
    sources: Any = None,
) -> Dict[str, Any]:
    if sources is None:
        raise UsageError("grab_media 需要来源适配器（由组合根注入）")
    gate_rules.require_pass(config, force=force, now_ts=gate_rules.now_ts_of(clock))
    meta = staging.read_meta(run_id)
    age = staging.age_seconds(run_id, clock)
    if age > limits.STAGING_TTL_SECONDS:
        raise RunExpiredError("run %s 已过期（%.0f 秒），请重新执行 web-read" % (run_id, age), extra={"run": run_id})
    web = staging.read_web(run_id)
    staging.read_diff(run_id)  # 阶段顺序：没有 diff 就不能进入 grab
    if limit is not None and int(limit) < 0:
        raise UsageError("--limit 不能为负数")
    limit = limits.COVER_MAX_PER_RUN if limit is None else min(int(limit), limits.COVER_MAX_PER_RUN)
    selected_keys = _select_subjects(web, subject_filter, config)
    rows_by_key = {str(row.get("key") or ""): row for row in web.get("subjects") or []}

    url_cache = repo.read_url_cache()

    def cache_hit(url: str, kind: str) -> str:
        name = url_cache.get(url) or ""
        if not name:
            return ""
        info = repo.inspect_cover(name)
        if info is None:
            return ""
        size, signature = info
        if not media.sniff(signature):
            return ""
        # 缓存头像只接受已归一化的小图，避免把超限原图直接当头像
        if kind == "avatar" and size > limits.AVATAR_MAX_BYTES:
            return ""
        return name

    # 构建任务列表（顺序确定：先头像后封面）；相同 (url, kind) 只下载一次
    unique_tasks, planned = _build_tasks(selected_keys, rows_by_key)

    results: List[Dict[str, Any]] = [None] * len(unique_tasks)  # type: ignore[list-item]
    media_files: Dict[str, Dict[str, Any]] = {}
    urls: Dict[str, str] = {}
    lock = threading.Lock()
    state = {"downloaded": 0, "failed": 0, "skipped": 0, "cache_hits": 0, "started": 0}
    deadline = clock.monotonic() + limits.COVER_BUDGET_SECONDS

    def handle(index: int, task: Dict[str, Any]) -> None:
        url = task["url"]
        kind = task["kind"]
        cached = cache_hit(url, kind)
        if cached:
            with lock:
                state["cache_hits"] += 1
                urls[url] = cached
                results[index] = {"status": "hit_cache", "file": "covers/%s" % cached, "error": ""}
            return
        with lock:
            if limit is not None and state["started"] >= int(limit):
                state["skipped"] += 1
                results[index] = {"status": "skipped", "file": "", "error": ""}
                return
            state["started"] += 1
        try:
            max_bytes = limits.AVATAR_MAX_BYTES if kind == "avatar" else limits.COVER_MAX_BYTES
            last_error: Optional[Exception] = None
            normalized = b""
            magic = ""
            for candidate in sources.bilibili.fallback_urls(url) or [url]:
                try:
                    headers = sources.bilibili.cover_headers(candidate)
                    response = http.get(candidate, headers=headers, timeout=limits.COVER_TIMEOUT, max_bytes=max_bytes, deadline=deadline)
                    data = response.body
                    if not media.sniff(data):
                        raise ValueError("不是 jpeg/png/webp 图片")
                    if len(data) > max_bytes:
                        raise ValueError("图片超过下载上限")
                    candidate_norm = media.normalize(data, kind)
                    candidate_magic = media.sniff(candidate_norm)
                    if not candidate_magic:
                        raise ValueError("归一化结果不是合法图片")
                    normalized = candidate_norm
                    magic = candidate_magic
                    break
                except Exception as exc:
                    last_error = exc
            if not magic:
                raise last_error or ValueError("图片下载失败")
            name = "%s.%s" % (hashlib.sha1(normalized).hexdigest(), _EXT_BY_MAGIC[magic])
            sha256 = hashlib.sha256(normalized).hexdigest()
            with lock:
                if not staging.has_media(run_id, name):
                    staging.write_media(run_id, name, normalized)
                media_files[name] = {"rel": "covers/%s" % name, "sha256": sha256, "bytes": len(normalized), "kind": kind}
                urls[url] = name
                state["downloaded"] += 1
                results[index] = {"status": "ok", "file": "covers/%s" % name, "error": ""}
        except Exception as exc:
            with lock:
                state["failed"] += 1
                results[index] = {"status": "error", "file": "", "error": str(exc) or type(exc).__name__}

    if unique_tasks:
        workers = max(1, min(limits.COVER_WORKERS, len(unique_tasks)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dailybrief-media") as pool:
            futures = [pool.submit(handle, index, task) for index, task in enumerate(unique_tasks)]
            for future in futures:
                future.result()

    subject_out: Dict[str, Dict[str, Any]] = {}
    item_out: List[Dict[str, Any]] = []
    for key in selected_keys:
        row = rows_by_key.get(key) or {}
        subject_out[key] = {
            "source": str(row.get("source") or ""),
            "key": key,
            "name": str(row.get("name") or ""),
            "avatar_url": str(row.get("avatar_url") or ""),
            "avatar_file": "",
            "status": "missing",
            "error": "",
        }
    for task in planned:
        result = results[task["unique_idx"]] or {"status": "error", "file": "", "error": "未执行"}
        if task["kind"] == "avatar":
            entry = subject_out[task["subject"]]
            entry["avatar_file"] = result["file"]
            entry["status"] = result["status"] if result["status"] in ("ok", "error", "hit_cache") else "missing"
            entry["error"] = result["error"]
        else:
            item_out.append(
                {
                    "subject": task["subject"],
                    "id": task["item_id"],
                    "cover_url": task["url"],
                    "cover_file": result["file"],
                    "status": result["status"],
                    "error": result["error"],
                }
            )
    # 没有头像 URL 的主体保持 missing；成功下载但为空的也记 missing
    batch = {
        "schema_version": 1,
        "run_id": run_id,
        "created_at": clock.now_iso(),
        "limit": int(limit) if limit is not None else None,
        "subjects": [subject_out[key] for key in selected_keys],
        "items": item_out,
        "media": dict(sorted(media_files.items())),
        "urls": dict(sorted(urls.items())),
        "stats": {
            "downloaded": state["downloaded"],
            "failed": state["failed"],
            "skipped": state["skipped"],
            "cache_hits": state["cache_hits"],
            "media": len(media_files),
            "subjects": len(selected_keys),
            "items": len(item_out),
        },
    }
    staging.write_batch(run_id, batch)
    return {
        "ok": True,
        "run": run_id,
        "subjects": len(selected_keys),
        "items": len(item_out),
        "media": len(media_files),
        "stats": batch["stats"],
        "limit": batch["limit"],
        "subjects_detail": [{"key": row["key"], "avatar_file": row["avatar_file"], "status": row["status"], "error": row["error"]} for row in batch["subjects"]],
    }
