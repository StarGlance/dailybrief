"""单元/集成测试：staging 存储、JSON 仓储、commit journal 与恢复、保留期清理。"""
from __future__ import annotations

import hashlib
import json

import pytest
import support
from adapters import atomic_fs
from adapters import commit_journal as journal_mod
from adapters.json_repository import JsonRepository
from adapters.staging_store import StagingStore
from domain import snapshot_rules, state as state_rules
from domain.errors import BusyError, DatabaseError, IoError, RunExpiredError, SchemaError, UsageError
from ports.clock import FakeClock
from shared import paths


def _meta(run_id: str, **over) -> dict:
    meta = {
        "schema_version": 1,
        "run_id": run_id,
        "created_at": "2026-06-10T08:00:00+08:00",
        "fetched_at": "2026-06-10T08:00:00+08:00",
        "date": "2026-06-10",
        "mode": "full",
        "selection_mode": "full",
        "gate_epoch": "2026-06-01T08:00:05+08:00",
        "expires_at": "2026-06-10T08:30:00+08:00",
        "subjects": [],
        "include_hot": True,
        "retention_days": 30,
        "people_cursor": 0,
        "next_cursor": 0,
        "advance_people_cursor": True,
        "config_sha256": "a" * 64,
        "store_baseline": "b" * 64,
        "tool_version": "8.0.0",
    }
    meta.update(over)
    return meta


def test_staging_new_run_write_and_read(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(clock)
    assert paths.RUN_ID_RE.match(run_id)
    assert staging.exists(run_id) is True
    staging.write_meta(run_id, _meta(run_id))
    assert staging.read_meta(run_id)["run_id"] == run_id
    assert staging.has_stage(run_id, "meta") is True and staging.has_stage(run_id, "web") is False
    with pytest.raises(UsageError):
        staging.read_web(run_id)


def test_staging_unknown_or_bad_run_id_rejected(skill_copy):
    staging = StagingStore(skill_copy)
    for bad in ("20200101-000000-deadbeef", "../escape", "bad"):
        with pytest.raises((RunExpiredError, UsageError)):
            staging.read_meta(bad)
    with pytest.raises(RunExpiredError):
        staging.read_meta("20260610-080000-abcdef01")


def test_staging_schema_and_run_id_mismatch(skill_copy):
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(FakeClock())
    with pytest.raises(SchemaError):
        staging.write_meta(run_id, {"schema_version": 1})
    staging.write_meta(run_id, _meta(run_id))
    # 手改 run_id → 读取时必须报 SchemaError
    import pathlib

    path = staging.run_dir(run_id) / "meta.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["run_id"] = "20260101-000000-00000000"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SchemaError):
        staging.read_meta(run_id)


def test_staging_media_and_snapshots(skill_copy):
    staging = StagingStore(skill_copy)
    clock = FakeClock()
    run_id = staging.new_run(clock)
    good_name = "a" * 40 + ".jpg"
    staging.write_media(run_id, good_name, b"img")
    assert staging.read_media(run_id, good_name) == b"img" and staging.has_media(run_id, good_name)
    staging.write_media(run_id, "_urls.json", b'{"urls":{}}')
    for bad in ("evil.txt", "../a.jpg", "a.jpg", "a" * 40 + ".gif"):
        with pytest.raises(UsageError):
            staging.write_media(run_id, bad, b"x")
    sha = "c" * 64
    staging.write_staged_snapshot(run_id, sha, b'{"x":1}')
    assert staging.read_staged_snapshot(run_id, sha) == b'{"x":1}' and staging.has_staged_snapshot(run_id, sha)
    with pytest.raises(UsageError):
        staging.write_staged_snapshot(run_id, "../../x", b"{}")


def test_staging_ttl_expiry_and_cleanup(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(clock)
    staging.write_meta(run_id, _meta(run_id))
    assert staging.age_seconds(run_id, clock) == pytest.approx(0)
    clock.advance(100)
    assert staging.age_seconds(run_id, clock) == pytest.approx(100)
    clock.advance(1800)
    expired_preview = staging.cleanup_expired(clock, dry_run=True)
    assert expired_preview == [run_id] and staging.exists(run_id)
    assert staging.cleanup_expired(clock, dry_run=False) == [run_id]
    assert staging.exists(run_id) is False
    with pytest.raises(RunExpiredError):
        staging.read_meta(run_id)


def test_staging_created_at_parsing(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(clock)
    staging.write_meta(run_id, _meta(run_id))
    assert staging.created_at(run_id) == "2026-06-10T08:00:00+08:00"
    assert staging.list_runs() == [run_id]


def test_staging_invalid_time_is_not_treated_as_fresh(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(clock)
    # 绕过写入 Schema，模拟崩溃/手改后留下的损坏 meta。
    (staging.run_dir(run_id) / "meta.json").write_text(json.dumps(_meta(run_id, created_at="not-a-time")), encoding="utf-8")
    with pytest.raises(SchemaError):
        staging.age_seconds(run_id, clock)
    assert staging.cleanup_expired_detailed(clock)["protected"] == [run_id]


def test_cleanup_protects_unfinished_journal(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    run_id = staging.new_run(clock)
    staging.write_meta(run_id, _meta(run_id))
    journal = journal_mod.new_journal(
        run_id=run_id, now=clock.now_iso(),
        baselines={"config_sha256": "a" * 64, "store_baseline": "b" * 64},
        planned_snapshots=[], planned_media=[], state_after=state_rules.default_state(),
        prune={"keep_from": "2026-05-12", "result_days": None},
    )
    staging.write_commit(run_id, journal)
    clock.advance(3600)
    result = staging.cleanup_expired_detailed(clock)
    assert result["protected"] == [run_id] and result["removed"] == []
    assert staging.exists(run_id)


# ---------------- JSON 仓储 ----------------

def _snap(source="rss", key="rss:example-com-abcd", name="订阅", items=None, fetched="2026-06-10T08:00:00+08:00"):
    from domain import models

    if items is None:
        items = [models.Item(id="i1", source=source, title="标题", url="https://example.com/1", published_at=fetched)]
    return snapshot_rules.build_snapshot_payload(source, key, name, items, fetched)


def test_repository_snapshot_roundtrip_and_validation(skill_copy):
    repo = JsonRepository(skill_copy)
    rel = "database/rss/example-com-abcd/2026-06-10/001.json"
    repo.write_snapshot_rel(rel, _snap())
    assert repo.snapshot_abs(rel) == skill_copy / rel
    rows = repo.scan_snapshots()
    assert len(rows) == 1 and rows[0]["source"] == "rss" and rows[0]["date"] == "2026-06-10"
    data = repo.load_snapshot(rel)
    assert data["subject"] == "rss:example-com-abcd"
    assert repo.list_snapshot_names("rss", "rss:example-com-abcd", "2026-06-10") == ["001.json"]
    names, last = repo.last_snapshot_for_date("rss", "rss:example-com-abcd", "2026-06-10")
    assert names == ["001.json"] and last["fingerprint"] == data["fingerprint"]
    with pytest.raises(Exception):
        repo.write_snapshot_rel("../escape.json", _snap())
    with pytest.raises(DatabaseError):
        repo.load_snapshot("database/rss/example-com-abcd/2026-06-10/999.json")


def test_repository_snapshot_bytes_are_not_reserialized(skill_copy):
    repo = JsonRepository(skill_copy)
    rel = "database/rss/example-com-abcd/2026-06-10/001.json"
    raw = (json.dumps(_snap(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    repo.write_snapshot_bytes(rel, raw)
    assert repo.snapshot_abs(rel).read_bytes() == raw


def test_repository_url_cache_covers_and_gc(skill_copy):
    repo = JsonRepository(skill_copy)
    used = "a" * 40 + ".jpg"
    unused = "b" * 40 + ".jpg"
    repo.write_media(used, support.PNG_BYTES)
    repo.write_media(unused, support.PNG_BYTES)
    from domain import models

    item = models.Item(id="i1", source="rss", title="标题", url="https://example.com/1", cover_file=used)
    repo.write_snapshot_rel("database/rss/example-com-abcd/2026-06-10/001.json", _snap(items=[item]))
    assert repo.read_cover(used) == support.PNG_BYTES and repo.read_cover(unused) == support.PNG_BYTES
    assert repo.read_cover("../x.jpg") is None
    assert repo.has_cover(used) is True and repo.has_cover("missing.jpg") is False
    inspected = repo.inspect_cover(used)
    assert inspected == (len(support.PNG_BYTES), support.PNG_BYTES[:16])
    assert repo.referenced_covers() == {used}
    repo.write_url_cache({"https://example.com/img/a.png": used})
    assert repo.read_url_cache() == {"https://example.com/img/a.png": used}
    preview = repo.gc_covers(dry_run=True)
    assert preview["removed"] == [unused]
    assert repo.cover_abs(unused).exists()
    real = repo.gc_covers(dry_run=False)
    assert real["removed"] == [unused] and not repo.cover_abs(unused).exists()
    assert repo.cover_abs(used).exists()
    assert repo.cover_abs("_urls.json").exists()
    assert repo.delete_cover("_" + "a" * 39 + ".jpg") is False


def test_repository_snapshot_index_matches_latest_and_history(skill_copy):
    from domain import models

    repo = JsonRepository(skill_copy)
    old = "database/rss/example-com-abcd/2026-06-09/001.json"
    new = "database/rss/example-com-abcd/2026-06-10/001.json"
    repo.write_snapshot_rel(old, _snap(fetched="2026-06-09T08:00:00+08:00", items=[models.Item(id="old", source="rss", title="旧", url="https://example.com/old", published_at="2026-06-09T08:00:00+08:00")]))
    repo.write_snapshot_rel(new, _snap(items=[models.Item(id="new", source="rss", title="新", url="https://example.com/new", published_at="2026-06-10T08:00:00+08:00")]))
    index = repo.snapshot_index()
    rows = index[("rss", "rss:example-com-abcd")]
    assert [(row["date"], row["sequence"]) for row in rows] == [("2026-06-09", "001"), ("2026-06-10", "001")]
    direct_latest = repo.latest_snapshot("rss", "rss:example-com-abcd", "2026-06-10")
    indexed_latest = repo.latest_snapshot("rss", "rss:example-com-abcd", "2026-06-10", index=index)
    assert direct_latest is not None and indexed_latest is not None
    assert (direct_latest[0]["date"], direct_latest[0]["path"], direct_latest[1]) == (indexed_latest[0]["date"], indexed_latest[0]["path"], indexed_latest[1])
    direct_history = repo.history_keys("rss", "rss:example-com-abcd", "2026-06-10T12:00:00+08:00")
    indexed_history = repo.history_keys("rss", "rss:example-com-abcd", "2026-06-10T12:00:00+08:00", index=index)
    assert direct_history == indexed_history and "old" in direct_history[0]


def test_repository_baseline_changes_on_snapshot_and_state(skill_copy):
    from domain import models

    repo = JsonRepository(skill_copy)
    rel = "database/rss/example-com-abcd/2026-06-10/001.json"
    first = repo.store_baseline()
    assert repo.store_baseline() == first
    repo.write_snapshot_rel(rel, _snap())
    second = repo.store_baseline()
    assert second != first
    assert repo.store_baseline() == second
    # 同路径、同字节大小的原子改写也会改变父目录 mtime，必须触发基线变化
    old_size = repo.snapshot_abs(rel).stat().st_size
    rewritten = _snap(items=[models.Item(id="i2", source="rss", title="标题", url="https://example.com/2", published_at="2026-06-10T08:00:00+08:00")])
    repo.write_snapshot_rel(rel, rewritten)
    assert repo.snapshot_abs(rel).stat().st_size == old_size
    third = repo.store_baseline()
    assert third != second
    repo.save_state(state_rules.build_state(fetched_at="2026-06-10T08:00:00+08:00", retention_days=30, people_cursor=0, subjects=[]))
    fourth = repo.store_baseline()
    assert fourth != third
    assert repo.store_baseline() == fourth
    assert repo.read_state()["last_fetch_at"] == "2026-06-10T08:00:00+08:00"
    assert repo.load_state_checked()["schema_version"] == 1
    repo.snapshot_abs(rel).unlink()
    fifth = repo.store_baseline()
    assert fifth != fourth
    paths.state_path(skill_copy).write_text("{broken", encoding="utf-8")
    assert repo.read_state() == {}
    with pytest.raises(DatabaseError):
        repo.load_state_checked()


def test_repository_prune_date_dirs_and_results(skill_copy):
    repo = JsonRepository(skill_copy)
    for date in ("2026-05-01", "2026-05-09", "2026-05-10"):
        repo.write_snapshot_rel("database/rss/example-com-abcd/%s/001.json" % date, _snap())
    preview = repo.prune_date_dirs("2026-05-10", dry_run=True)
    assert preview["removed"] == ["database/rss/example-com-abcd/2026-05-01", "database/rss/example-com-abcd/2026-05-09"]
    assert repo.snapshot_abs("database/rss/example-com-abcd/2026-05-01/001.json").exists()
    real = repo.prune_date_dirs("2026-05-10", dry_run=False)
    assert real["removed"] == preview["removed"] and real["failed"] == []
    assert not repo.snapshot_abs("database/rss/example-com-abcd/2026-05-01/001.json").exists()
    assert repo.snapshot_abs("database/rss/example-com-abcd/2026-05-10/001.json").exists()
    for name in ("2026-06-01-第1期.html", "2026-06-10-第1期.html", "全库搜索.html", "notes.txt"):
        repo.publish_result(name, b"<html>" + name.encode())
    result_preview = repo.prune_results("2026-06-10", dry_run=True)
    assert result_preview["removed"] == ["2026-06-01-第1期.html"]
    result_real = repo.prune_results("2026-06-10", dry_run=False)
    assert result_real["removed"] == ["2026-06-01-第1期.html"]
    assert repo.read_result("2026-06-10-第1期.html") is not None
    assert repo.read_result("全库搜索.html") is not None


def test_repository_result_publish_sequence(skill_copy):
    repo = JsonRepository(skill_copy)
    assert repo.next_sequence("2026-06-10") == 1
    repo.publish_result("2026-06-10-第1期.html", b"<html>1")
    assert repo.next_sequence("2026-06-10") == 2
    assert repo.issue_files() == [("2026-06-10", 1, "2026-06-10-第1期.html")]
    newest = repo.newest_issue()
    assert newest[0] == "2026-06-10"
    repo.publish_result("2026-06-11-第1期.html", b"<html>2")
    assert repo.newest_issue()[0] == "2026-06-11"
    assert len(repo.issue_files()) == 2
    with pytest.raises(Exception):
        repo.publish_result("../evil.html", b"x")


def test_repository_config_and_lock(skill_copy):
    repo = JsonRepository(skill_copy)
    assert repo.config_exists() is False
    config = repo.load()
    assert config["settings"]["热榜条数"] == 10
    repo.save(config)
    assert repo.config_exists() is True and repo.load()["version"] == 1
    bad = skill_copy / "config.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(Exception):
        repo.load()

    from adapters.lock_filelock import LockFactory

    factory = LockFactory(skill_copy)
    first = factory.lock(timeout=0.1).acquire()
    try:
        with pytest.raises(BusyError):
            factory.lock(timeout=0.1).acquire()
    finally:
        first.release()
    with factory.lock(timeout=0.5):
        pass


# ---------------- commit journal ----------------

def _journal_setup(skill_copy):
    clock = FakeClock()
    staging = StagingStore(skill_copy)
    repo = JsonRepository(skill_copy)
    run_id = staging.new_run(clock)
    staging.write_meta(run_id, _meta(run_id, store_baseline=repo.store_baseline()))
    snap = _snap()
    snap_bytes = atomic_fs.dumps_json(snap).encode("utf-8")
    snap_sha = hashlib.sha256(snap_bytes).hexdigest()
    staging.write_staged_snapshot(run_id, snap_sha, snap_bytes)
    media_bytes = support.PNG_BYTES
    media_name = hashlib.sha1(media_bytes).hexdigest() + ".png"
    media_sha = hashlib.sha256(media_bytes).hexdigest()
    staging.write_media(run_id, media_name, media_bytes)
    state_after = state_rules.build_state(fetched_at="2026-06-10T08:00:00+08:00", retention_days=30, people_cursor=1, subjects=[{"source": "rss", "key": "rss:example-com-abcd", "name": "订阅", "items": [1]}])
    journal = journal_mod.new_journal(
        run_id=run_id,
        now=clock.now_iso(),
        baselines={"config_sha256": "a" * 64, "store_baseline": repo.store_baseline()},
        planned_snapshots=[{"rel": "database/rss/example-com-abcd/2026-06-10/001.json", "sha256": snap_sha}],
        planned_media=[{"rel": "covers/" + media_name, "sha256": media_sha, "bytes": len(media_bytes), "source": media_name, "role": "cover"}],
        state_after=state_after,
        prune={"keep_from": "2026-05-12", "result_days": None},
    )
    return clock, staging, repo, run_id, journal


def test_commit_journal_full_apply_and_idempotent(skill_copy):
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    assert journal["phase"] == "prepared"
    staging.write_commit(run_id, journal)
    result = journal_mod.apply_journal(staging, repo, run_id, staging.read_commit(run_id), clock)
    assert result["phase"] == "committed"
    assert repo.snapshot_abs("database/rss/example-com-abcd/2026-06-10/001.json").is_file()
    assert repo.read_state()["people_cursor"] == 1
    assert len(result["applied"]["media"]) == 1 and len(result["applied"]["snapshots"]) == 1
    assert result["applied"]["prune"]["removed"] == []
    summary = journal_mod.commit_summary(result)
    assert summary["snapshots_written"] == 1 and summary["media_written"] == 1
    again = journal_mod.apply_journal(staging, repo, run_id, staging.read_commit(run_id), clock)
    assert again["phase"] == "committed" and again["applied"]["media"] == result["applied"]["media"]


def test_commit_journal_resume_from_applying_after_partial_apply(skill_copy):
    """模拟提交中崩溃：journal 停在 applying，部分媒体已写；再次 apply 必须补齐且幂等。"""
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    journal["phase"] = "applying"
    # 模拟崩溃前已写完一个媒体文件、但 applied.media 为空（journal 未落盘）
    media_rel = journal["planned_media"][0]["rel"]
    name = media_rel.split("/", 1)[1]
    repo.write_media(name, support.PNG_BYTES)
    staging.write_commit(run_id, journal)
    resumed = journal_mod.apply_journal(staging, repo, run_id, staging.read_commit(run_id), clock)
    assert resumed["phase"] == "committed"
    assert resumed["applied"]["media"] == [media_rel]
    assert repo.snapshot_abs("database/rss/example-com-abcd/2026-06-10/001.json").is_file()
    assert repo.read_state()["people_cursor"] == 1


def test_commit_journal_resumes_multiple_media_without_duplicates(skill_copy):
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    extra_bytes = support._png(size=(120, 80), color=(10, 20, 30))
    extra_name = hashlib.sha1(extra_bytes).hexdigest() + ".png"
    staging.write_media(run_id, extra_name, extra_bytes)
    journal["planned_media"].append({
        "rel": "covers/" + extra_name,
        "sha256": hashlib.sha256(extra_bytes).hexdigest(),
        "bytes": len(extra_bytes),
        "source": extra_name,
        "role": "cover",
    })
    journal["phase"] = "applying"
    first_rel = journal["planned_media"][0]["rel"]
    second_rel = journal["planned_media"][1]["rel"]
    repo.write_media(first_rel.split("/", 1)[1], support.PNG_BYTES)
    staging.write_commit(run_id, journal)

    resumed = journal_mod.apply_journal(staging, repo, run_id, staging.read_commit(run_id), clock)
    assert resumed["phase"] == "committed"
    assert resumed["applied"]["media"] == [first_rel, second_rel]
    assert len(set(resumed["applied"]["media"])) == 2
    assert repo.snapshot_abs("database/rss/example-com-abcd/2026-06-10/001.json").is_file()
    assert repo.load_state_checked()["people_cursor"] == 1


def test_commit_journal_hash_mismatch_records_error(skill_copy):
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    journal["phase"] = "applying"
    staging.write_commit(run_id, journal)
    # 篡改 staging 里已暂存的媒体字节（文件名不变）
    name = journal["planned_media"][0]["source"]
    staging.run_dir(run_id).joinpath("media", name).write_bytes(b"tampered")
    with pytest.raises(DatabaseError):
        journal_mod.apply_journal(staging, repo, run_id, staging.read_commit(run_id), clock)
    saved = staging.read_commit(run_id)
    assert saved["phase"] == "applying" and "哈希不一致" in saved["error"]
    # 目标快照目录不得被写入
    assert not repo.snapshot_abs("database/rss/example-com-abcd/2026-06-10/001.json").exists()


def test_commit_journal_rejects_invalid_phase_and_conflicting_media(skill_copy):
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    journal_mod.save(staging, run_id, journal, clock.now_iso())
    bad = dict(journal, phase="bogus")
    with pytest.raises(DatabaseError):
        journal_mod.apply_journal(staging, repo, run_id, bad, clock)
    # 目标位置已有不同内容的同名媒体 → 冲突
    name = journal["planned_media"][0]["rel"].split("/", 1)[1]
    repo.write_media(name, b"different content")
    with pytest.raises(DatabaseError):
        journal_mod.apply_journal(staging, repo, run_id, journal, clock)
    assert "不同内容" in staging.read_commit(run_id)["error"]


def test_commit_journal_missing_staging_media(skill_copy):
    clock, staging, repo, run_id, journal = _journal_setup(skill_copy)
    name = journal["planned_media"][0]["source"]
    staging.run_dir(run_id).joinpath("media", name).unlink()
    with pytest.raises(IoError):
        journal_mod.apply_journal(staging, repo, run_id, journal, clock)
    assert staging.read_commit(run_id)["phase"] == "applying"