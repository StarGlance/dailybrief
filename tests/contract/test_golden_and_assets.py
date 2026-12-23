"""契约测试：v7 golden 逐字节一致、固定资产哈希不变、raw 协议形状稳定。"""
from __future__ import annotations

import hashlib

import support
from adapters.json_repository import JsonRepository
from usecases import render_issue


def test_fixed_assets_unchanged(skill_root, fixtures_dir):
    """冻结资产对照固定夹具；8.0.0 仅有意修正 search.js 空态命令文案并同步夹具。"""
    fixed = support.load_vec("fixed-assets.json")
    for rel, row in fixed.items():
        path = skill_root / rel
        assert path.is_file(), rel
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], rel
        assert path.stat().st_size == row["bytes"], rel


def test_golden_page_hash_matches_v7(skill_copy):
    """同一份夹具快照在 v8 下生成的 HTML / DATA 哈希必须与 v7 golden 完全一致。"""
    root = skill_copy
    support.seed_golden_repo(JsonRepository(root))
    repo = JsonRepository(root)
    config = repo.load()
    page = render_issue.build_page(repo, config, "2026-06-10")
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    digest, data_digest, html = support.html_digests(page["file"], version)
    golden = support.load_vec("golden.json")
    assert digest == golden["GOLDEN_SHA256"]
    assert data_digest == golden["GOLDEN_DATA"]
    assert page["items"] == 9
    assert "示例UP主" in html


def test_golden_search_page_and_idempotent(skill_copy):
    """搜索页首次生成 changed=True，第二次逐字节相同 changed=False。"""
    from usecases import refresh_search

    root = skill_copy
    support.seed_golden_repo(JsonRepository(root))
    repo = JsonRepository(root)
    config = repo.load()
    first = refresh_search.refresh_search(repo, config, as_of="2026-06-10")
    assert first["changed"] is True
    assert first["name"] == "全库搜索.html"
    assert first["total"] == 10
    second = refresh_search.refresh_search(repo, config, as_of="2026-06-10")
    assert second["changed"] is False
    assert second["bytes"] == first["bytes"]
    assert repo.read_result("全库搜索.html") is not None


def test_search_backlink_uses_numeric_issue_sequence(skill_copy):
    from usecases import refresh_search

    repo = JsonRepository(skill_copy)
    repo.publish_result("2026-06-10-第2期.html", b"two")
    repo.publish_result("2026-06-10-第10期.html", b"ten")
    refresh_search.refresh_search(repo, repo.load(), as_of="2026-06-10")
    html = repo.read_result("全库搜索.html").decode("utf-8-sig")
    assert "← 打开 2026-06-10-第10期.html" in html
    assert "← 打开 2026-06-10-第2期.html" not in html


def test_golden_page_is_deterministic_across_sequence(skill_copy):
    """同一天再渲染一期：期号递增为第 2 期，快照数据不变。"""
    root = skill_copy
    support.seed_golden_repo(JsonRepository(root))
    repo = JsonRepository(root)
    config = repo.load()
    first = render_issue.build_page(repo, config, "2026-06-10")
    second = render_issue.build_page(repo, config, "2026-06-10")
    assert first["name"] == "2026-06-10-第1期.html"
    assert second["name"] == "2026-06-10-第2期.html"
    assert second["items"] == first["items"]


def test_template_files_present(skill_root):
    template = skill_root / "assets" / "template"
    for name in ("page.html", "style.css", "ui.js", "app.js", "search.html", "search.js"):
        assert (template / name).is_file(), name