"""pytest 共享夹具：把 scripts/ 与 tests/ 加入 sys.path，提供临时 skill 副本与 Fake 服务。"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
SCRIPTS = ROOT / "scripts"
for entry in (str(SCRIPTS), str(TESTS_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

sys.dont_write_bytecode = True

FIXTURES = TESTS_DIR / "fixtures" / "v701"

_COPY_ITEMS = ("scripts", "assets", "references", "schemas", "SKILL.md", "VERSION", "LICENSE", "pyproject.toml", "agents", "manifest.json")


def copy_skill(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for name in _COPY_ITEMS:
        source = ROOT / name
        if not source.exists():
            continue
        target = dest / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, target)
    # 临时副本只携带部分 skill 文件；裁剪 manifest 条目使其与副本内容一致。
    manifest_path = dest / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"] = [row for row in manifest.get("files") or [] if (dest / str(row.get("path") or "")).is_file()]
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


@pytest.fixture(scope="session")
def skill_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def skill_copy(tmp_path: Path) -> Path:
    return copy_skill(tmp_path / "skill")


@pytest.fixture
def clock():
    from ports.clock import FakeClock

    return FakeClock()


@pytest.fixture
def app(skill_copy: Path, clock):
    import support

    return support.make_app(skill_copy, clock=clock)


@pytest.fixture
def fake_http():
    import support

    return support.FakeHttp()