"""文档、版本、agents 与代码卫生契约：版本四处一致、文档无旧命令、分层依赖方向、锁文件齐全。"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSION = "8.0.0"
OLD_COMMANDS_RE = re.compile(r"\b(entry|fetch|build)\b")
NEW_COMMANDS = ("menu", "people", "zones", "settings", "inspect", "web-read", "diff", "grab", "update", "render", "search", "cleanup", "check", "run")


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_version_files_agree():
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VERSION
    skill = _read("SKILL.md")
    assert 'version: "%s"' % VERSION in skill
    assert re.search(r'^name: dailybrief$', skill, re.M) and "display_name:" in skill
    pyproject = _read("pyproject.toml")
    assert 'version = "%s"' % VERSION in pyproject and 'requires-python = ">=3.11"' in pyproject
    constants = _read("scripts/shared/constants.py")
    assert '"dailybrief/%s"' % VERSION in constants
    cli_py = _read("scripts/cli.py")
    assert "DailyBrief %s" % VERSION in cli_py
    manifest = _read("manifest.json")
    import json

    data = json.loads(manifest)
    assert data["version"] == VERSION and data["name"] == "dailybrief"
    paths = {row["path"] for row in data["files"]}
    for required in ("SKILL.md", "README.md", "CHANGELOG.md", "SECURITY.md", "VERSION", "pyproject.toml", "requirements.lock", "requirements-image.lock", "requirements-dev.lock", "references/manual.md", "references/maintain.md", "references/design-notes.md", "references/menu.md", "docs/behavior-matrix.md", "docs/behavior-matrix.json", "docs/porting-invariants-v701.md", "agents/doubao.yaml", "agents/claude-code.yaml", "tools/pack.py", "tools/build_manifest.py", "tools/verify_release.py", "tests/run_tests.py", "tests/legacy_v701/test_behavior_matrix.py"):
        assert required in paths, required
    assert any(p.startswith("docs/adr/") for p in paths) and any(p.startswith("tests/e2e/") for p in paths)
    assert "manifest.json" not in paths
    assert not any(p.startswith(("database/", "result/", "dist/")) or p.endswith(".pyc") or "__pycache__" in p for p in paths)


def test_skill_and_agents_use_v8_commands():
    for rel in ("SKILL.md", "README.md", "references/manual.md"):
        text = _read(rel)
        if rel == "SKILL.md":
            for name in NEW_COMMANDS:
                assert name in text, (rel, name)
        assert not OLD_COMMANDS_RE.search(text), rel
    doubao = _read("agents/doubao.yaml")
    claude = _read("agents/claude-code.yaml")
    assert "menu --mark-only" in doubao and "menu --choose" in doubao
    assert doubao.split("\n", 1)[1] == claude.split("\n", 1)[1]  # 除注释首行外同源
    for text in (doubao, claude):
        assert not OLD_COMMANDS_RE.search(text)
        assert "每日社媒简报" in text and "allow_implicit_invocation: true" in text
    menu = _read("references/menu.md")
    for digit in "12345678":
        assert "%s｜" % digit in menu
    assert "回数字继续" in menu


def test_user_visible_text_has_no_retired_commands():
    for rel in ("assets/template/app.js", "assets/template/search.js", "assets/template/page.html", "assets/template/search.html"):
        assert not OLD_COMMANDS_RE.search(_read(rel)), rel
    for path in (ROOT / "scripts" / "presentation").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not OLD_COMMANDS_RE.search(node.value), (path.name, node.lineno, node.value)
    assert "web-read" in _read("assets/template/search.js")


def test_docs_and_locks_exist():
    files = [
        "README.md", "CHANGELOG.md", "SECURITY.md", "LICENSE",
        "references/manual.md", "references/maintain.md", "references/design-notes.md", "references/menu.md",
        "docs/porting-invariants-v701.md", "docs/behavior-matrix.md", "docs/behavior-matrix.json",
        "docs/adr/0001-layered-architecture.md", "docs/adr/0002-adapt-mature-libraries.md",
        "docs/adr/0003-staging-and-commit-journal.md", "docs/adr/0004-frozen-render-and-media.md",
        "docs/adr/0005-secure-release-chain.md",
        "requirements.lock", "requirements-image.lock", "requirements-dev.lock",
    ]
    for rel in files:
        assert (ROOT / rel).is_file(), rel
    readme = _read("README.md")
    for token in ("Python", "3.11", "Pillow", "requirements.lock", "pytest", "tests/run_tests.py", "manifest", "verify"):
        assert token in readme, token
    security = _read("SECURITY.md")
    for token in ("urllib3", "feedparser", "defusedxml", "filelock", "commit journal", "ZIP", "SSRF", "钉扎"):
        assert token in security, token
    maintain = _read("references/maintain.md")
    for token in ("build_manifest.py", "pack.py", "verify_release.py", "live_canary.py", "requirements.lock"):
        assert token in maintain, token
    for lock in ("requirements.lock", "requirements-image.lock", "requirements-dev.lock"):
        text = _read(lock)
        assert "==" in text and not OLD_COMMANDS_RE.search(text)
    run_lock = _read("requirements.lock")
    for mod in ("click", "urllib3", "feedparser", "defusedxml", "filelock", "jsonschema", "rfc3339-validator", "six", "tenacity"):
        assert mod + "==" in run_lock, mod


def test_known_limits_and_invariants_present():
    changelog = _read("CHANGELOG.md")
    assert "## 8.0.0 —" in changelog and "已知限制" in changelog and "无稳定性保证" in changelog
    assert "## 7.0.1" in changelog  # 历史保留不重写
    invariants = _read("docs/porting-invariants-v701.md")
    for i in range(1, 21):
        assert "| I%d |" % i in invariants
    assert "与 v7 的有意差异" in invariants
    matrix = _read("docs/behavior-matrix.md")
    assert "283" in matrix and "test_release" in matrix and "test_search" in matrix
    design = _read("references/design-notes.md")
    assert "## 14." in design and "## 1." in design


def _import_roots(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_script_layering_and_hygiene():
    local = {"domain", "ports", "adapters", "presentation", "usecases", "commands", "shared", "cli_text", "bootstrap"}
    rules = {
        "domain": {"domain", "shared"},
        "ports": {"ports", "domain", "shared"},
        "presentation": {"presentation", "domain", "ports", "shared"},
        "usecases": {"usecases", "domain", "ports", "presentation", "shared"},
        "commands": {"commands", "usecases", "domain", "ports", "shared", "cli_text", "bootstrap"},
    }
    for layer, allowed in rules.items():
        for path in sorted((ROOT / "scripts" / layer).glob("*.py")):
            roots = _import_roots(path) & local
            extra = roots - allowed
            assert not extra, "%s 违反分层依赖方向：%s 引入了 %s" % (path.name, layer, sorted(extra))
    # 不存在的旧模块名不应再被引用
    for path in sorted((ROOT / "scripts").rglob("*.py")):
        roots = _import_roots(path)
        assert not ({"compose", "database", "config", "models", "paths", "render", "search", "media", "doctor", "entry"} & roots), path
    # cli_text 必须作为顶层模块直接引入，不能从 shared 包转出
    for path in sorted((ROOT / "scripts").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "from shared import cli_text" not in text and "shared.cli_text" not in text, path
    # 领域层不直接接触网络/文件锁/第三方库
    for path in sorted((ROOT / "scripts" / "domain").glob("*.py")):
        roots = _import_roots(path)
        assert not ({"urllib3", "click", "feedparser", "filelock", "jsonschema", "tenacity", "PIL", "os", "subprocess"} & roots), path
    # CLI 必须使用 Click，且每个顶层命令都有对应模块
    cli_roots = _import_roots(ROOT / "scripts" / "cli.py")
    assert "click" in cli_roots and "bootstrap" in cli_roots
    cli_text = _read("scripts/cli_text.py")
    assert "def " in cli_text and "click" not in cli_text
    # 每个脚本都能编译（语法级卫生）
    for path in sorted((ROOT / "scripts").rglob("*.py")):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
