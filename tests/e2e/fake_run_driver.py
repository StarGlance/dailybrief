"""e2e 辅助：在独立子进程中用 FakeHttp 跑 `run --json`，验证真实 CLI 入口的完整编排（不联网）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT / "scripts"), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import cli  # noqa: E402
import support  # noqa: E402
from ports.clock import FakeClock  # noqa: E402


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: fake_run_driver.py <skill_dir> <command>", file=sys.stderr)
        return 1
    skill = Path(sys.argv[1])
    command = sys.argv[2]
    app = support.make_app(skill, clock=FakeClock(), http=support.standard_http())
    support.seed_config(app.repo, people=support.DEFAULT_PEOPLE)
    return cli.main([command, "--json"], app=app)


if __name__ == "__main__":
    sys.exit(main())
