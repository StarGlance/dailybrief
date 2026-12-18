import json
import re
import unittest
from pathlib import Path
import support
class DocsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(support.SKILL_ROOT)
    def _r(self, rel):
        return (self.root / rel).read_text(encoding='utf-8')
    def test_version_files_agree(self):
        v = self._r('VERSION').strip()
        self.assertEqual(v, '7.0.1')
        self.assertIn('version: "%s"' % v, self._r('SKILL.md'))
        self.assertIn('dailybrief/%s' % v, self._r('scripts/safe_http.py'))
        self.assertIn(v, self._r('scripts/cli.py'))
    def test_frontmatter_names_the_skill(self):
        s = self._r('SKILL.md')
        self.assertTrue(s.startswith('---'))
        self.assertIn('name: dailybrief', s)
        self.assertIn('display_name:', s)
    def test_skill_points_to_menu_file(self):
        s = self._r('SKILL.md')
        self.assertIn('references/menu.md', s)
        self.assertIn('原样输出', s)
        self.assertNotIn('已加载 skill', s)
    def test_menu_has_eight_numbered_items(self):
        self.assertEqual(re.findall(r'^(\d)｜', self._r('references/menu.md'), flags=re.MULTILINE), [str(i) for i in range(1, 9)])
    def test_reference_files_exist(self):
        for n in ('menu.md', 'manual.md', 'maintain.md', 'design-notes.md'):
            self.assertTrue((self.root / 'references' / n).is_file(), n)
    def test_readme_mentions_the_commands(self):
        r = self._r('README.md')
        for cmd in ('python scripts/cli.py entry', 'python scripts/cli.py run', 'python scripts/cli.py build', 'python scripts/cli.py doctor check'):
            self.assertIn(cmd, r)
        for target in ('references/manual.md', 'CHANGELOG.md'):
            self.assertIn('(%s)' % target, r)
            self.assertTrue((self.root / target).is_file(), target)
    def test_changelog_marks_breaking_changes(self):
        c = self._r('CHANGELOG.md')
        for v in ('7.0.0-beta.2', '7.0.0-beta.3', '7.0.0-beta.4', '7.0.0-beta.5', '7.0.0-beta.6', '7.0.0-beta.7', '7.0.0-beta.8'):
            self.assertIn(v, c)
        self.assertIn('破坏性变更', c)
        self.assertIn('111 KB', c)
        self.assertIn('第N期.html', c)
    def test_wording_and_design_notes(self):
        self.assertIn('拷单文件给手机', self._r('references/design-notes.md'))
        self.assertIn('单文件日报', self._r('README.md'))
        self.assertIn('拷到手机', self._r('SKILL.md'))
        n = self._r('references/design-notes.md')
        for h in ('缓存与 304 移除', '宿主桥移除', '体积预算（单文件内联）', 'HTTP 永禁', 'NEW 语义边界', 'schema 校验收缩', 'beta.7 瘦身、提速与结构取舍', 'beta.8 单文件化与交互修正'):
            self.assertIn(h, n)
    def test_maintain_no_longer_points_at_removed_registries(self):
        m = self._r('references/maintain.md')
        self.assertNotIn('SOURCE_TOPS', m)
        self.assertNotIn('SOURCES', m)
    def test_skill_documents_the_stop_protocol(self):
        s = self._r('SKILL.md')
        for tok in ('STOP 协议', 'entry --mark-only', 'DAILYBRIEF_ALLOW_FORCE'):
            self.assertIn(tok, s)
    def test_skill_lists_person_enable_disable(self):
        s = self._r('SKILL.md')
        self.assertIn('edit person enable', s)
        self.assertIn('edit person disable', s)
    def test_trigger_words_are_narrowed(self):
        m = re.search(r'^description:\s*(.+)$', self._r('SKILL.md'), flags=re.MULTILINE)
        self.assertIsNotNone(m)
        d = m.group(1)
        for bad in ('早报', '信息汇总', '日报'):
            self.assertNotIn(bad, d)
        self.assertIn('每日社媒简报', d)
        self.assertIn('news-summary', d)
    def test_readme_documents_news_summary_exclusion(self):
        r = self._r('README.md')
        for tok in ('news-summary', '二选一', '不要同时启用'):
            self.assertIn(tok, r)
    def test_agent_manifests_shared_interface(self):
        a, b = self._r('agents/doubao.yaml'), self._r('agents/openai.yaml')
        self.assertEqual(a, b)
        self.assertIn('allow_implicit_invocation', a)
    def test_readme_has_no_hardcoded_version(self):
        r = self._r('README.md')
        self.assertNotIn('7.0.0-beta', r)
        self.assertNotIn('7.0.0', r)
    def test_known_limits_single_source(self):
        c = self._r('CHANGELOG.md')
        self.assertEqual(c.count('### 已知限制'), 1)
        for tok in ('B 站', '抖音搜索页', '轮转', '只读', 'gzip', 'UTF-8', '手改快照', '+08:00'):
            self.assertIn(tok, c)
        s = self._r('SKILL.md')
        self.assertIn('CHANGELOG.md', s)
        self.assertIn('已知限制', s)
        n = self._r('references/design-notes.md')
        for tok in ('gzip', '重审条件', '热榜链接语义'):
            self.assertIn(tok, n)
    def test_porting_invariants_doc(self):
        inv = self._r('docs/porting-invariants.md')
        for i in range(1, 18):
            self.assertIn('I%d' % i, inv)
        self.assertGreaterEqual(len(set(re.findall(r'test_[a-z0-9_]+', inv))), 10)
        for tok in ('test_layout_controls_and_assets', 'test_twenty_by_twenty_fixture_has_compact_initial_output', 'HTTPS-only'):
            self.assertIn(tok, inv)
        self.assertTrue((self.root / 'docs' / 'review-response-7.0.0-beta.2.md').is_file())
    def test_porting_invariants_reference_real_tests(self):
        inv = self._r('docs/porting-invariants.md')
        known = set()
        for path in (self.root / 'tests').glob('test_*.py'):
            known.update(re.findall(r'def (test_[a-z0-9_]+)', path.read_text(encoding='utf-8')))
        modules = {path.stem for path in (self.root / 'tests').glob('test_*.py')}
        for name in sorted(set(re.findall(r'test_[a-z0-9_]+', inv))):
            if name in modules:
                continue
            self.assertIn(name, known, name)
    def test_docs_cover_single_file_and_layout(self):
        r, s, man, m, n = self._r('README.md'), self._r('SKILL.md'), self._r('references/manual.md'), self._r('references/maintain.md'), self._r('references/design-notes.md')
        for t in (s, man, m):
            self.assertIn('ui.js', t)
        for t in (s, man):
            for tok in ('热榜', '关注', '结果', '20 条', '首字'):
                self.assertIn(tok, t)
        for tok in ('热榜', '关注', '单文件'):
            self.assertIn(tok, r)
        for mod in ('commands.py', 'cli_text.py', 'media.py', 'ui.js'):
            self.assertIn(mod, m)
        for t in (m, n):
            self.assertIn('38 个生产文件', t)
            self.assertIn('dailybrief-data', t)
        for tok in ('data-hot-cols', '--search-cols', 'detail-N', 'DETAIL_ITEMS_MAX', 'PAGE_DATA_MAX_BYTES', '{{STYLE}}', '{{APP_JS}}', 'data-asset'):
            self.assertIn(tok, m)
        self.assertNotIn('{{DETAILS}}', m)
        self.assertIn('Apple Design 借鉴边界', n)
        self.assertIn('六键', n)
        self.assertIn('PAGE_DATA_MAX_BYTES', n)
        for t in (r, s, man, m):
            self.assertIn('第N期', t)
            self.assertIn('全库搜索.html', t)
        self.assertNotIn('images/', r)
        self.assertNotIn('data.js', r)
    def test_repo_ci_and_git_hygiene_files(self):
        manifest_paths = {row['path'] for row in json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))['files']}
        for repo_file in ('.github/workflows/ci.yml', '.gitignore', '.gitattributes'):
            self.assertNotIn(repo_file, manifest_paths)
        ci = self.root / '.github' / 'workflows' / 'ci.yml'
        ignore_path = self.root / '.gitignore'
        attrs_path = self.root / '.gitattributes'
        if not any(path.exists() for path in (ci, ignore_path, attrs_path)):
            return
        for path in (ci, ignore_path, attrs_path):
            self.assertTrue(path.is_file(), path)
        ci_text = ci.read_text(encoding='utf-8')
        for os_name in ('ubuntu-24.04', 'ubuntu-26.04', 'windows-latest', 'macos-15-intel'):
            self.assertIn(os_name, ci_text)
        for py in ('3.8', '3.12'):
            self.assertIn(py, ci_text)
        for token in ('tests/run_tests.py', 'build_manifest.py', 'doctor', 'pack.py', 'verify_release.py', 'PYTHONDONTWRITEBYTECODE'):
            self.assertIn(token, ci_text)
        ignore = ignore_path.read_text(encoding='utf-8')
        for token in ('config.json', 'database/', 'result/', 'dist/', '__pycache__'):
            self.assertIn(token, ignore)
        attrs = attrs_path.read_text(encoding='utf-8')
        self.assertIn('eol=lf', attrs)
    def test_security_documents_full_text_scan_and_beta7_boundaries(self):
        sec = self._r('SECURITY.md')
        for tok in ('全文', 'DOCTYPE', 'ENTITY', '双向控制', '零宽', 'HTTPS-only', 'allow_http', 'https_url', 'dailybrief-data', 'json_for_script', 'innerHTML', 'mkstemp', 'textContent'):
            self.assertIn(tok, sec)
    def test_readme_documents_utf8_directory_risk(self):
        c = self._r('CHANGELOG.md')
        for tok in ('UTF-8', '热榜', 'up主'):
            self.assertIn(tok, c)
    def test_readme_documents_writable_skill_dir(self):
        c = self._r('CHANGELOG.md')
        self.assertIn('只读', c)
        self.assertIn('可写', c)
if __name__ == '__main__':
    unittest.main()
