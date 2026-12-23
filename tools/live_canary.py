#!/usr/bin/env python3
"""可选真实联网冒烟（不在离线测试中运行）：在临时目录里用真实网络跑一次 run。

用法：
  python3 tools/live_canary.py --allow-network
  python3 tools/live_canary.py --allow-network --url https://example.com/feed.xml --name 示例订阅

说明：
- 需要当前网络能访问 api.bilibili.com / iesdouyin.com / 目标 RSS；沙箱/代理返回 403 时会报 E_FETCH_ALL。
- 默认只放一个热榜 + 一个可选 RSS，不读取也不修改真实 config.json / database/。
- 退出码：0 成功；1 未授权网络或环境错误；2 可预期任务错误（如全部来源抓取失败）。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys

sys.dont_write_bytecode = True
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _copy_skill(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("scripts", "assets", "schemas", "references", "VERSION", "manifest.json"):
        source = ROOT / name
        if not source.exists():
            continue
        if source.is_dir():
            shutil.copytree(source, dest / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, dest / name)
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DailyBrief 真实联网冒烟（可选）")
    parser.add_argument("--allow-network", action="store_true", help="确认允许访问真实网络")
    parser.add_argument("--url", default="", help="可选：额外抓一个 RSS 地址")
    parser.add_argument("--name", default="RSS订阅", help="RSS 显示名")
    args = parser.parse_args(argv)
    if not args.allow_network:
        print("未运行：需要显式加 --allow-network 才会访问真实网络。", file=sys.stderr)
        return 1
    work = Path(tempfile.mkdtemp(prefix="dailybrief-canary-"))
    try:
        skill = _copy_skill(work / "skill")
        sys.path.insert(0, str(skill / "scripts"))
        from bootstrap import build_app  # noqa: E402
        from domain import config_rules  # noqa: E402
        import cli  # noqa: E402

        app = build_app(skill)
        config = config_rules.default_config()
        config["onboarding"].update({"seen_at": "2026-01-01T00:00:00+08:00", "menu_version": 1, "choice": 1, "chosen_at": "2026-01-01T00:00:01+08:00", "awaiting_choice": False, "awaiting_since": ""})
        if args.url:
            config["people"].append({"platform": "rss", "name": args.name, "url": args.url, "enabled": True})
        app.repo.save(config)
        output = []
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = cli.main(["run", "--json"], app=app)
        output.append(buf.getvalue())
        try:
            payload = json.loads(output[0])
        except ValueError:
            payload = None
        if code == 0 and payload:
            print("live canary OK：run=%s items=%d page=%s" % (payload.get("run"), (payload.get("render") or {}).get("items", 0), (payload.get("render") or {}).get("name")))
        else:
            print(output[0][-2000:], file=sys.stderr)
            print("live canary 失败：exit=%s" % code, file=sys.stderr)
        return 0 if code == 0 else 2
    except Exception as exc:  # 环境/导入错误
        print("live canary 环境错误：%s：%s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(str(work), ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())