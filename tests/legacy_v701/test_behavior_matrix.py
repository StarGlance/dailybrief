"""旧行为迁移校验：v7.0.1 的 283 个旧测试逐项映射到真实存在的 v8 测试，无缺口、无弱挂。"""
from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "v701" / "legacy_tests.json"
MATRIX_JSON = ROOT / "docs" / "behavior-matrix.json"
MATRIX_MD = ROOT / "docs" / "behavior-matrix.md"


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _collect_v8_tests() -> set:
    found = set()
    for path in sorted((ROOT / "tests").rglob("test_*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                found.add("%s::%s" % (rel, node.name))
    return found


def test_legacy_fixture_has_283_cases():
    fixture = _load(FIXTURE)
    assert fixture["source"] == "dailybrief-7.0.1" and fixture["total"] == 283
    names = ["%s.%s" % (m["module"], t) for m in fixture["modules"] for t in m["tests"]]
    assert len(names) == 283 and len(set(names)) == 283
    counts = {m["module"]: len(m["tests"]) for m in fixture["modules"]}
    assert sum(counts.values()) == 283
    for module, count in {
        "test_cli": 25, "test_compose": 10, "test_config": 19, "test_database": 21, "test_docs": 23,
        "test_doctor": 9, "test_e2e": 9, "test_entry_gate": 9, "test_fetch": 27, "test_golden": 3,
        "test_hygiene": 1, "test_new_and_blocks": 13, "test_paths_lock": 7, "test_release": 21,
        "test_render": 28, "test_safe_http": 18, "test_search": 23, "test_sources": 17,
    }.items():
        assert counts.get(module) == count, module


def test_behavior_matrix_covers_all_legacy_cases():
    fixture = _load(FIXTURE)
    matrix = _load(MATRIX_JSON)
    assert matrix["legacy_total"] == 283 and matrix["source"] == "dailybrief-7.0.1"
    legacy_names = {"%s.%s" % (m["module"], t) for m in fixture["modules"] for t in m["tests"]}
    case_names = [c["legacy"] for c in matrix["cases"]]
    assert len(case_names) == 283 and len(set(case_names)) == 283
    assert set(case_names) == legacy_names
    for case in matrix["cases"]:
        assert case["contract_module"] in {m["module"] for m in fixture["modules"]}
        assert isinstance(case["v8_tests"], list) and case["v8_tests"], case["legacy"]
    assert len(matrix["modules"]) == len(fixture["modules"]) == 18
    counts = {m["module"]: len(m["tests"]) for m in fixture["modules"]}
    for row in matrix["modules"]:
        module = row["legacy_module"].split("/")[-1][:-3]
        assert row["legacy_count"] == counts[module]
        assert row["contract"].strip() and row["v8_tests"]
    md = MATRIX_MD.read_text(encoding="utf-8")
    assert "283" in md and "合计" in md
    for module in counts:
        assert "tests/%s.py" % module in md


def test_behavior_matrix_targets_exist():
    matrix = _load(MATRIX_JSON)
    existing = _collect_v8_tests()
    missing = []
    referenced = set()
    for case in matrix["cases"]:
        for target in case["v8_tests"]:
            referenced.add(target)
            if target not in existing:
                missing.append((case["legacy"], target))
    assert not missing, missing[:10]
    assert len(referenced) >= 60, "映射覆盖的新测试过少：%d" % len(referenced)
    # 每个目标测试文件都真实存在且位于契约测试分层中
    for target in referenced:
        rel = target.split("::", 1)[0]
        assert (ROOT / rel).is_file(), rel
        assert rel.startswith(("tests/contract/", "tests/unit/", "tests/integration/", "tests/e2e/", "tests/tools/", "tests/legacy_v701/")), rel


def test_every_legacy_module_has_behavior_contract():
    matrix = _load(MATRIX_JSON)
    contracts = {row["legacy_module"]: row["contract"] for row in matrix["modules"]}
    for module, contract in contracts.items():
        assert len(contract) >= 10, module
    # 全部目标去重后覆盖至少 8 种测试文件（防止把 283 项都挂到同一个测试）
    files = {t.split("::", 1)[0] for case in matrix["cases"] for t in case["v8_tests"]}
    assert len(files) >= 8
