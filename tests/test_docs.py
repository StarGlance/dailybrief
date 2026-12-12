from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


class DocsTests(unittest.TestCase):
    def test_menu_wording_matches_capabilities(self):
        menu = read("references/menu.md")
        self.assertIn("默认时间 8:00", menu)
        self.assertIn("筛选内容", menu)
        self.assertNotIn("默认每天 8:00 出日报", menu)

    def test_skill_keeps_search_trigger_words(self):
        skill = read("SKILL.md")
        self.assertIn("定向搜索", skill)
        self.assertIn("筛选", skill)

    def test_manual_documents_local_filter_and_cap(self):
        manual = read("references/manual.md")
        self.assertIn("不发起上游搜索", manual)
        self.assertIn("单次最多抓前 30", manual)

    def test_readme_states_status_and_not_sdk(self):
        readme = read("README.md")
        self.assertIn("6.3.0", readme)
        self.assertIn("不是可直接 import 的 SDK", readme)

    def test_maintain_documents_new_states(self):
        maintain = read("references/maintain.md")
        self.assertIn("revalidated", maintain)
        self.assertIn("mode_counts", maintain)


if __name__ == "__main__":
    unittest.main()
