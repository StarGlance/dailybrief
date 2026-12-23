"""单元测试：领域纯函数（identity / models / config / snapshot / diff / rotation / gate / state）。"""
from __future__ import annotations

import copy
import hashlib

import pytest
import support
from domain import config_rules, diff_rules, gate, models, rotation, snapshot_rules, state as state_rules
from domain import identity
from domain.errors import ConfigError, GateError, RunStaleError
from domain.identity import (
    config_sha256,
    content_fingerprint,
    content_key,
    normalize_url,
    parse_bilibili_mid,
    person_identity,
    rss_feed_key,
    rss_slug,
    stable_id,
    subject_dir_name,
)
from ports.clock import FakeClock


# ---------------- identity / models ----------------

@pytest.mark.parametrize("raw,expected", list(support.load_vec("identity_vectors.json")["normalize_url"].items()))
def test_normalize_url_vectors(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw,expected", list(support.load_vec("identity_vectors.json")["parse_bilibili_mid"].items()))
def test_parse_bilibili_mid_vectors(raw, expected):
    assert parse_bilibili_mid(raw) == expected


@pytest.mark.parametrize("raw,expected", list(support.load_vec("identity_vectors.json")["rss_feed_key"].items()))
def test_rss_feed_key_vectors(raw, expected):
    assert rss_feed_key(raw) == expected


@pytest.mark.parametrize("raw,expected", list(support.load_vec("identity_vectors.json")["rss_slug"].items()))
def test_rss_slug_vectors(raw, expected):
    assert rss_slug(raw) == expected


@pytest.mark.parametrize("platform,uid,url,expected", support.load_vec("identity_vectors.json")["person_identity"])
def test_person_identity_vectors(platform, uid, url, expected):
    assert person_identity(platform, uid, url) == expected


@pytest.mark.parametrize("source,key,expected", support.load_vec("identity_vectors.json")["subject_dir_name"])
def test_subject_dir_name_vectors(source, key, expected):
    assert subject_dir_name(source, key) == expected


@pytest.mark.parametrize("row", support.load_vec("item_vectors.json")["stable_id"])
def test_stable_id_vectors(row):
    data = row["input"]
    assert stable_id(data["source"], data.get("native_id", ""), data.get("url", ""), data.get("title", ""), data.get("summary", "")) == row["expected"]


def test_content_key_and_fingerprint_vectors():
    vec = support.load_vec("item_vectors.json")
    assert content_key(*vec["content_key"]["input"]) == vec["content_key"]["expected"]
    fp = vec["content_fingerprint"]
    items = [models.Item(id=row[0], source="rss", title=row[1], published_at=row[2]) for row in fp["items"]]
    assert content_fingerprint(items) == fp["expected"]


def test_config_sha256_ignores_onboarding():
    config = config_rules.default_config()
    first = config_sha256(config)
    config["onboarding"]["seen_at"] = "2026-06-01T08:00:00+08:00"
    config["onboarding"]["choice"] = 3
    assert config_sha256(config) == first
    config["settings"][config_rules.SETTING_HOT] = 20
    assert config_sha256(config) != first


def test_clean_text_safe_url_https_url():
    assert models.clean_text("<b>标题</b>\n  多余   空格") == "标题 多余 空格"
    assert models.safe_url("javascript:alert(1)") == ""
    assert models.safe_url("http://example.com/a?utm_source=x") == "http://example.com/a?utm_source=x"
    assert models.safe_url("//example.com/a.jpg") == "https://example.com/a.jpg"
    assert models.https_url("http://i0.hdslb.com/a.jpg") == "https://i0.hdslb.com/a.jpg"
    assert models.safe_url("data:text/html,x") == ""


def test_normalize_item_wire_roundtrip():
    raw = {
        "source": "bilibili", "bvid": "BV1xx", "title": "<em>标题</em>", "description": "简介",
        "url": "https://www.bilibili.com/video/BV1xx?spm_id_from=333", "pic": "//i0.hdslb.com/a.jpg",
        "pubdate": 1700000000, "author": "UP",
    }
    item = models.normalize_item(raw, "bilibili")
    assert item.title == "标题"
    assert item.url == "https://www.bilibili.com/video/BV1xx?spm_id_from=333"
    assert item.cover.startswith("https://i0.hdslb.com/")
    wire = models.item_to_wire(item)
    again = models.item_from_wire(wire)
    assert again.id == item.id and again.title == item.title and again.url == item.url


def test_normalize_many_dedupes_and_limits():
    raw_items = [{"title": "同标题", "summary": "同摘要"} for _ in range(5)]
    items = models.normalize_many(raw_items, "rss")
    assert len(items) == 1


# ---------------- config_rules ----------------

def _vector_config():
    config = config_rules.default_config()
    config["people"] = [
        {"platform": "bilibili", "name": "甲", "uid": "1001", "enabled": True},
        {"platform": "bilibili", "name": "乙", "uid": "1002", "enabled": True},
        {"platform": "bilibili", "name": "丙", "uid": "", "url": "https://space.bilibili.com/1003", "enabled": True},
        {"platform": "rss", "name": "订阅", "url": "https://example.com/feed", "enabled": True},
    ]
    return config_rules.validate_config(config)


def test_config_vectors_people_and_resolve():
    vec = support.load_vec("config_vectors.json")
    config = _vector_config()
    assert len(config["people"]) == vec["people_count"]
    config_rules.validate_config(config)
    identities = [config_rules.person_identity_of(person) for person in config["people"]]
    assert identities == vec["identities"]
    for raw, expected in vec["resolve_any"].items():
        if raw == "同名":
            continue  # 需两名同名成员，单独由 test_resolve_ambiguous_name 覆盖
        assert config_rules.resolve_person_any(config, raw) == expected, raw


def test_resolve_ambiguous_name_returns_empty():
    config = config_rules.default_config()
    config["people"] = [
        {"platform": "bilibili", "name": "同名", "uid": "1", "enabled": True},
        {"platform": "bilibili", "name": "同名", "uid": "2", "enabled": True},
    ]
    assert config_rules.resolve_person_any(config, "同名") == ""


def test_add_person_updates_existing_and_renames():
    vec = support.load_vec("config_vectors.json")["people_after_rename"]
    config = _vector_config()
    info = config_rules.add_person(config, "bilibili", name=vec["name"], uid="1001")
    assert info["action"] == vec["action"]
    assert info["person"]["name"] == vec["name"]
    assert len(config["people"]) == vec["count"]


def test_add_person_validation_errors():
    config = config_rules.default_config()
    with pytest.raises(ConfigError):
        config_rules.add_person(config, "bilibili", name="缺UID", uid="")
    with pytest.raises(ConfigError):
        config_rules.add_person(config, "rss", name="坏链接", url="ftp://example.com/feed")
    with pytest.raises(ConfigError):
        config_rules.add_person(config, "weibo", name="不支持", uid="1")


def test_remove_person_cleans_zones():
    config = _vector_config()
    config_rules.add_zone(config, "科技", ["甲", "乙"])
    info = config_rules.remove_person(config, "bilibili:1001")
    assert info["action"] == "removed" and info["zones_updated"] == 1
    assert config["zones"][0]["members"] == ["bilibili:1002"]
    with pytest.raises(ConfigError):
        config_rules.remove_person(config, "bilibili:9999")


def test_person_enable_disable():
    config = _vector_config()
    assert config_rules.set_person_enabled(config, "bilibili:1002", False)["action"] == "disabled"
    assert [p.get("uid") for p in config_rules.enabled_people(config)] == ["1001", "1003", None]
    assert config_rules.set_person_enabled(config, "bilibili:1002", True)["action"] == "enabled"
    assert len(config_rules.enabled_people(config)) == 4
    with pytest.raises(ConfigError):
        config_rules.set_person_enabled(config, "bilibili:9999", True)


def test_zone_lifecycle():
    config = _vector_config()
    info = config_rules.add_zone(config, "科技", ["甲"])
    assert info == {"action": "zone-added", "zone": "科技", "members": ["bilibili:1001"]}
    with pytest.raises(ConfigError):
        config_rules.add_zone(config, "科技")
    with pytest.raises(ConfigError):
        config_rules.add_zone(config, "", [])
    renamed = config_rules.rename_zone(config, "科技", "硬核科技")
    assert renamed == {"action": "zone-renamed", "from": "科技", "to": "硬核科技"}
    with pytest.raises(ConfigError):
        config_rules.rename_zone(config, "不存在", "新名")
    added = config_rules.assign_zone(config, "硬核科技", ["乙", "bilibili:1003"])
    assert set(added["added"]) == {"bilibili:1002", "bilibili:1003"}
    removed = config_rules.unassign_zone(config, "硬核科技", "乙")
    assert removed["removed"] == ["bilibili:1002"]
    assert config_rules.remove_zone(config, "硬核科技")["action"] == "zone-removed"
    with pytest.raises(ConfigError):
        config_rules.remove_zone(config, "硬核科技")


def test_settings_set_and_bounds():
    config = config_rules.default_config()
    info = config_rules.set_setting(config, config_rules.SETTING_HOT, "15")
    assert info["value"] == 15 and config["settings"]["热榜条数"] == 15
    assert config_rules.set_setting(config, config_rules.SETTING_COVERS, "false")["value"] is False
    assert config_rules.set_setting(config, config_rules.SETTING_TIME, "07:05")["value"] == "07:05"
    for bad in ("0", "31", "abc", ""):
        with pytest.raises(ConfigError):
            config_rules.set_setting(config, config_rules.SETTING_HOT, bad)
    with pytest.raises(ConfigError):
        config_rules.set_setting(config, config_rules.SETTING_TIME, "25:00")
    with pytest.raises(ConfigError):
        config_rules.set_setting(config, "未知键", "1")


def test_onboarding_mark_choose_and_ttl():
    config = config_rules.default_config()
    assert config_rules.is_onboarded(config) is False
    config_rules.mark_seen(config, awaiting_choice=True, now="2026-06-10T08:00:00+08:00")
    assert config_rules.is_onboarded(config) is True
    ts = FakeClock(iso="2026-06-10T08:00:00+08:00").now().timestamp()
    assert config_rules.needs_choice(config, now_ts=ts + 60) is True
    assert config_rules.needs_choice(config, now_ts=ts + 31 * 60) is False
    config_rules.choose(config, 0, now="2026-06-10T08:00:05+08:00")
    assert config["onboarding"]["choice"] == 8
    assert config_rules.needs_choice(config, now_ts=ts + 60) is False
    with pytest.raises(ConfigError):
        config_rules.choose(config, 9)
    with pytest.raises(ConfigError):
        config_rules.choose(config, "abc")


# ---------------- gate ----------------

def test_gate_decide_states():
    fresh = config_rules.default_config()
    decision = gate.decide(fresh)
    assert decision["blocked"] is True and decision["reason"] == "first-run"
    with pytest.raises(GateError) as err:
        gate.require_pass(fresh)
    assert err.value.must_stop is True and err.value.code == "E_GATE"
    assert gate.decide(fresh, force=True)["blocked"] is False

    clock = FakeClock(iso="2026-06-10T08:00:00+08:00")
    marked = config_rules.default_config()
    config_rules.mark_seen(marked, awaiting_choice=True, now=clock.now_iso())
    assert gate.decide(marked, now_ts=clock.now().timestamp())["reason"] == "awaiting_choice"
    clock.advance(31 * 60)
    assert gate.decide(marked, now_ts=clock.now().timestamp())["blocked"] is False  # 过期放行，避免卡死定时任务
    chosen = copy.deepcopy(marked)
    config_rules.choose(chosen, 2, now=clock.now_iso())
    assert gate.decide(chosen, now_ts=clock.now().timestamp())["action"] == "pass"
    with pytest.raises(GateError) as err2:
        gate.decide(chosen, mark_only=True, chosen=3)
    assert err2.value.code == "E_USAGE"


def test_gate_mark_only_and_choose_decisions():
    config = config_rules.default_config()
    marked = gate.decide(config, mark_only=True, now="2026-06-10T08:00:00+08:00")
    assert marked["action"] == "marked" and config["onboarding"]["awaiting_choice"] is True
    chosen = gate.decide(config, chosen=5, now="2026-06-10T08:01:00+08:00")
    assert chosen["action"] == "chosen" and chosen["choice"] == 5 and chosen["ready"] is True


def test_gate_update_after_fetch_closes_waiting():
    config = config_rules.default_config()
    config_rules.mark_seen(config, awaiting_choice=True, now="2026-06-10T08:00:00+08:00")
    assert gate.update_after_fetch(config, True, now="2026-06-10T08:05:00+08:00") is True
    assert config["onboarding"]["awaiting_choice"] is False
    assert gate.update_after_fetch(config, True) is False


# ---------------- snapshot / diff / rotation / state ----------------

def _item(id_, title="标题", url="https://example.com/a", published_at="2026-06-10T12:00:00+08:00"):
    return models.Item(id=id_, source="rss", title=title, summary="摘要", url=url, published_at=published_at)


def test_snapshot_payload_and_validation():
    items = [_item("a"), _item("b", url="https://example.com/b")]
    payload = snapshot_rules.build_snapshot_payload("rss", "rss:example-com-1", "订阅", items, "2026-06-10T08:00:00+08:00")
    assert payload["subject"] == "rss:example-com-1"
    assert len(payload["fingerprint"]) == 40
    validated = snapshot_rules.validate_snapshot(payload)
    assert validated["schema_version"] == 1
    snapshot_rules.validate_snapshot(support.load_vec("snapshot_example.json"))
    with pytest.raises(Exception):
        snapshot_rules.validate_snapshot({"schema_version": 1})
    with pytest.raises(ValueError):
        snapshot_rules.validate_snapshot({**payload, "schema_version": 9})
    assert snapshot_rules.avatar_file_of({"avatar_file": "../evil.jpg"}) == "covers/evil.jpg"


def test_snapshot_avatar_cover_normalization():
    assert snapshot_rules.normalize_avatar_file("covers/a.jpg") == "covers/a.jpg"
    assert snapshot_rules.normalize_avatar_file("a.jpg") == "covers/a.jpg"
    assert snapshot_rules.normalize_avatar_file("") == ""
    assert snapshot_rules.normalize_avatar_file("../x.jpg") == "covers/x.jpg"  # 只取文件名，路径段被丢弃
    assert snapshot_rules.normalize_avatar_file("_urls.json") == ""
    assert snapshot_rules.normalize_avatar_file("...") == "covers/..."
    assert snapshot_rules.avatar_file_of({"avatar_file": "covers/a.jpg"}) == "covers/a.jpg"
    assert snapshot_rules.normalize_cover_file("covers/x.png") == "x.png"
    assert snapshot_rules.normalize_cover_file("x.png") == "x.png"
    assert snapshot_rules.normalize_cover_file("../..") == ""
    assert snapshot_rules.normalize_cover_file("_urls.json") == ""


def test_choose_target_new_overwrite_sequence():
    items = [_item("a")]
    payload = snapshot_rules.build_snapshot_payload("rss", "rss:x", "订阅", items, "2026-06-10T08:00:00+08:00")
    fp = payload["fingerprint"]
    assert snapshot_rules.choose_target([], None, fp) == ("001.json", False)
    assert snapshot_rules.choose_target([], payload, fp) == ("001.json", False)
    same = snapshot_rules.choose_target(["001.json"], payload, fp)
    assert same == ("001.json", True)
    other = snapshot_rules.build_snapshot_payload("rss", "rss:x", "订阅", [_item("b")], "2026-06-10T09:00:00+08:00")
    assert snapshot_rules.choose_target(["001.json"], payload, other["fingerprint"]) == ("002.json", False)
    assert snapshot_rules.choose_target(["001.json", "002.json"], payload, other["fingerprint"]) == ("003.json", False)
    with pytest.raises(RunStaleError, match="999"):
        snapshot_rules.choose_target(["999.json"], payload, other["fingerprint"])


def test_snapshot_rel_path_shapes():
    assert diff_rules.snapshot_rel_path("douyin_hot", "hot", "2026-06-10", "001.json") == "database/热榜/2026-06-10/001.json"
    assert diff_rules.snapshot_rel_path("bilibili", "bilibili:1001", "2026-06-10", "001.json") == "database/up主/1001/2026-06-10/001.json"
    assert diff_rules.snapshot_rel_path("rss", "rss:example-com-abcd", "2026-06-10", "001.json") == "database/rss/example-com-abcd/2026-06-10/001.json"
    with pytest.raises(ValueError):
        diff_rules.snapshot_rel_path("weibo", "x", "2026-06-10", "001.json")


def _drift_item(row):
    return models.Item(id=row[0], source="rss", native_id=row[1], title=row[2], summary=row[3], url=row[4], published_at=row[5])


@pytest.mark.parametrize("scenario", support.load_vec("drift_matrix.json"), ids=lambda s: s["scenario"])
def test_drift_matrix_new_flags(scenario):
    day1 = [_drift_item(row) for row in scenario["day1"]]
    day2 = [_drift_item(row) for row in scenario["day2"]]
    seen_ids = {item.id for item in day1}
    seen_urls = {normalize_url(item.url) for item in day1 if item.url}
    flagged = diff_rules.new_flags(day2, seen_ids, seen_urls)
    for item in day2:
        expected = scenario["expected"][item.id]
        assert (item.id in flagged) is expected["is_new"], scenario["scenario"]
        assert item.title == expected["title"] and item.summary == expected["summary"] and item.url == expected["url"]


def test_drift_matrix_classify_changes():
    matrix = {row["scenario"]: row for row in support.load_vec("drift_matrix.json")}

    def changes(name):
        row = matrix[name]
        return diff_rules.classify_changes([_drift_item(r) for r in row["day2"]], [_drift_item(r) for r in row["day1"]])

    assert changes("identical_item_next_day") == []
    assert changes("title_drift_same_id") == [{"id": "same-id", "fields": ["title"]}]
    assert changes("summary_drift_same_id") == [{"id": "same-id", "fields": ["summary"]}]
    assert changes("url_drift_same_id") == [{"id": "same-id", "fields": ["url"]}]
    assert changes("guid_drift_same_url") == []
    assert changes("brand_new_item") == []


def test_plan_subject_diff_status_and_totals():
    items = [_item("a"), _item("b", url="https://example.com/b")]
    ok = diff_rules.plan_subject_diff(source="rss", key="rss:x", name="订阅", date_str="2026-06-10", items=items, new_ids=["a"], existing_names=[], last_payload=None)
    assert ok["status"] == "ok" and ok["snapshot_name"] == "001.json" and ok["new_items"] == 1 and ok["fingerprint"]
    empty = diff_rules.plan_subject_diff(source="rss", key="rss:y", name="空", date_str="2026-06-10", items=[], new_ids=[])
    assert empty["status"] == "empty" and empty["snapshot"] is None
    err = diff_rules.plan_subject_diff(source="rss", key="rss:z", name="错", date_str="2026-06-10", items=[], new_ids=[], error="boom")
    assert err["status"] == "error" and err["error"] == "boom"
    totals = diff_rules.diff_totals([ok, empty, err])
    assert totals == {"subjects": 3, "snapshots": 1, "overwritten": 0, "new_snapshots": 1, "new_items": 1, "items": 2, "errors": 1}


def test_apply_cover_mapping_and_build_snapshot_for_diff():
    items = [_item("a"), _item("b", url="https://example.com/b")]
    diff_rules.apply_cover_mapping(items, {"a": "abc.png", "x|b": "def.jpg"}, subject="x")
    assert items[0].cover_file == "abc.png" and items[1].cover_file == "def.jpg"
    row = {"source": "rss", "key": "rss:x", "name": "订阅", "avatar_file": "", "overwrite": True}
    previous = {"avatar_file": "covers/avatar.jpg"}
    payload = diff_rules.build_snapshot_for_diff(row, items, "2026-06-10T08:00:00+08:00", previous=previous)
    assert payload["avatar_file"] == "covers/avatar.jpg"
    assert payload["items"][0]["cover_file"] == "abc.png"
    row_with_bad_plan = dict(row, fingerprint="0" * 40)
    with pytest.raises(RunStaleError, match="指纹"):
        diff_rules.build_snapshot_for_diff(row_with_bad_plan, items, "2026-06-10T08:00:00+08:00", previous=previous)


def test_rotation_select_people_small_and_large():
    people = [{"uid": str(i)} for i in range(5)]
    chosen, cursor = rotation.select_people(people, 0)
    assert len(chosen) == 5 and cursor == 0
    many = [{"uid": str(i)} for i in range(35)]
    chosen, cursor = rotation.select_people(many, 0)
    assert len(chosen) == 30 and cursor == 30
    chosen2, cursor2 = rotation.select_people(many, 30)
    assert [p["uid"] for p in chosen2][:5] == ["30", "31", "32", "33", "34"]
    assert [p["uid"] for p in chosen2][5:] == [str(i) for i in range(25)]
    assert len(chosen2) == 30 and cursor2 == 25
    assert rotation.next_cursor(35, 30, 30) == 25
    assert rotation.next_cursor(5, 0, 5) == 0


def test_state_build_and_validate():
    example = support.load_vec("state_example.json")
    assert state_rules.validate_state(example)["schema_version"] == 1
    rows = [{"source": "douyin_hot", "key": "hot", "name": "抖音热榜", "items": [1, 2, 3]}, {"source": "bilibili", "key": "bilibili:1", "name": "甲", "items": [], "error": "x"}]
    state = state_rules.build_state(fetched_at="2026-06-10T08:00:00+08:00", retention_days=30, people_cursor=2, subjects=rows)
    assert state["subjects"][0]["items"] == 3 and state["subjects"][1]["error"] == "x"
    assert state["people_cursor"] == 2
    bad = copy.deepcopy(state)
    del bad["subjects"]
    with pytest.raises(ValueError):
        state_rules.validate_state(bad)
    with pytest.raises(ValueError):
        state_rules.validate_state({**state, "schema_version": 9})