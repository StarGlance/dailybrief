"""契约测试：9 个 JSON Schema 合法、样例通过、坏数据被拒。"""
from __future__ import annotations

import copy

import pytest
import support
from adapters import schema_jsonschema as schemas
from domain import config_rules, snapshot_rules, state as state_rules
from domain.errors import SchemaError

SCHEMA_NAMES = ("config", "snapshot", "state", "staging-run", "web-read", "diff", "media-batch", "commit-journal", "cache")


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_valid_draft2020(name, skill_root):
    schema = schemas.load_schema(name, skill_root)
    assert isinstance(schema, dict)
    assert schemas.validator_for(name, skill_root) is not None


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_file_exists(name, skill_root):
    assert (skill_root / "schemas" / f"{name}.schema.json").is_file()


def test_config_schema_accepts_default_and_people(skill_root):
    config = config_rules.default_config()
    config["people"].append({"platform": "bilibili", "name": "甲", "uid": "1001", "enabled": True})
    config["zones"].append({"name": "科技", "members": ["bilibili:1001"]})
    schemas.validate("config", config, skill_root)
    bad = copy.deepcopy(config)
    bad["settings"]["热榜条数"] = 999
    with pytest.raises(SchemaError):
        schemas.validate("config", bad, skill_root)


def test_snapshot_schema_accepts_example_and_rejects_bad(skill_root):
    example = support.load_vec("snapshot_example.json")
    schemas.validate("snapshot", example, skill_root)
    bad = copy.deepcopy(example)
    bad["schema_version"] = 2
    with pytest.raises(SchemaError):
        schemas.validate("snapshot", bad, skill_root)
    bad2 = copy.deepcopy(example)
    del bad2["items"][0]["title"]
    with pytest.raises(SchemaError):
        schemas.validate("snapshot", bad2, skill_root)


def test_state_schema_accepts_vector(skill_root):
    example = support.load_vec("state_example.json")
    state_rules.validate_state(example)
    schemas.validate("state", example, skill_root)
    bad = copy.deepcopy(example)
    bad["schema_version"] = 99
    with pytest.raises(SchemaError):
        schemas.validate("state", bad, skill_root)


def test_unknown_schema_raises(skill_root):
    with pytest.raises(SchemaError):
        schemas.load_schema("no-such-schema", skill_root)


def test_staging_and_journal_schemas_cover_minimal_docs(skill_root):
    """staging-run 接受完整 meta 文档并拒绝坏 run_id/模式；commit-journal 拒绝非法 phase。"""
    meta = {
        "schema_version": 1,
        "run_id": "20260610-080000-abcdef01",
        "created_at": "2026-06-10T08:00:00+08:00",
        "fetched_at": "2026-06-10T08:00:00+08:00",
        "date": "2026-06-10",
        "mode": "full",
        "selection_mode": "full",
        "gate_epoch": "2026-06-10T08:00:00+08:00",
        "expires_at": "2026-06-10T08:30:00+08:00",
        "subjects": ["bilibili:112200"],
        "include_hot": True,
        "retention_days": 30,
        "people_cursor": 0,
        "next_cursor": 1,
        "advance_people_cursor": True,
        "config_sha256": "a" * 64,
        "store_baseline": "b" * 64,
    }
    schemas.validate("staging-run", meta, skill_root)
    bad_time = dict(meta, created_at="not-a-time")
    with pytest.raises(SchemaError, match="date-time|not-a-time|时间"):
        schemas.validate("staging-run", bad_time, skill_root)
    bad_run = dict(meta, run_id="bad-run-id")
    with pytest.raises(SchemaError):
        schemas.validate("staging-run", bad_run, skill_root)
    bad_mode = dict(meta, mode="everything")
    with pytest.raises(SchemaError):
        schemas.validate("staging-run", bad_mode, skill_root)
    bad = {"schema_version": 1, "run_id": "20260610-080000-abcdef01", "phase": "bogus"}
    with pytest.raises(SchemaError):
        schemas.validate("commit-journal", bad, skill_root)