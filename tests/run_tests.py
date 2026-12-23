#!/usr/bin/env python3
"""DailyBrief 离线测试入口：等价于 python3 -m pytest tests -q。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        import pytest
    except ImportError:
        print("缺少 pytest：请先 python3 -m pip install -r requirements-dev.lock", file=sys.stderr)
        return 2
    cmd = [str(ROOT / "tests"), "-q"] + args
    return int(pytest.main(cmd))


if __name__ == "__main__":
    sys.exit(main())
