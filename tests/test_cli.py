import contextlib
import io
import json
import shlex
import sys
import unittest
import urllib.parse
import support
class CliTest(support.SkillTest):
    def test_version(self):
        _, out, _ = support.run_cli(self.root, '--version')
        self.assertIn('dailybrief %s' % (self.root / 'VERSION').read_text(encoding='utf-8').strip(), out)
    def test_fresh_run_is_blocked_by_menu(self):
        code, out, _ = support.run_cli(self.root, 'run')
        self.assertEqual(code, 0)
        self.assertIn('已加载 skill', out)
        self.assertIn('1｜今日简报', out)
        self.assertEqual(self.render.page_files(self.root), [])
    def test_mark_only_still_blocks(self):
        support.run_cli(self.root, 'entry', '--mark-only')
        code, out, _ = support.run_cli(self.root, 'build')
        self.assertEqual(code, 0)
        self.assertIn('请先回复 1–8', out)
        self.assertEqual(self.render.page_files(self.root), [])
    def test_choose_then_build(self):
        support.mark_ready(self.root)
        code, out, _ = support.run_cli(self.root, 'build')
        rows = self.render.page_files(self.root)
        self.assertEqual((code, '已生成' in out, [row['name'] for row in rows]), (0, True, ['%s-第1期.html' % self.models.today_str()]))
    def test_bad_date_exits_2(self):
        support.mark_ready(self.root)
        code, _, err = support.run_cli(self.root, 'build', '--date', '2026-13-01', expect=2)
        self.assertEqual(code, 2)
        self.assertIn('错误', err)
    def test_list_json_on_empty_database(self):
        payload = support.run_json(self.root, 'list')
        self.assertEqual((payload['ok'], payload['rows'], payload['days']), (True, [], 0))
    def test_show_schedule_gives_examples_only(self):
        p = support.run_json(self.root, 'show', 'schedule')
        self.assertEqual((p['time'], p['auto_install']), ('08:00', False))
        self.assertIn('cli.py run', p['cron'])
        self.assertIn('schtasks', p['schtasks'])
    def test_edit_rejects_unknown_setting_with_json_error(self):
        p = support.run_json(self.root, 'edit', 'setting', 'set', '--key', '不存在', '--value', '1', expect=2)
        self.assertEqual((p['ok'], p['code']), (False, 'E_CONFIG'))
        self.assertIn('设置项', p['error'])
    def test_edit_setting_roundtrip(self):
        p = support.run_json(self.root, 'edit', 'setting', 'set', '--key', '每人条数', '--value', '3')
        self.assertEqual(p['settings']['每人条数'], 3)
        self.assertEqual(support.run_json(self.root, 'show', 'config')['config']['settings']['每人条数'], 3)
    def test_edit_person_and_zone(self):
        support.run_json(self.root, 'edit', 'person', 'add', '--platform', 'bilibili', '--name', '甲', '--uid', '1001')
        support.run_json(self.root, 'edit', 'zone', 'add', '--name', '科技', '--member', '1001')
        self.assertEqual(support.run_json(self.root, 'show', 'people')['count'], 1)
        self.assertEqual(support.run_json(self.root, 'show', 'zones')['zones'][0]['members'], ['甲'])
        support.run_json(self.root, 'edit', 'person', 'rm', '--uid', '1001')
        self.assertEqual(support.run_json(self.root, 'show', 'people')['count'], 0)
        self.assertEqual(support.run_json(self.root, 'show', 'zones')['zones'][0]['members'], [])
    def test_json_flag_position_is_flexible(self):
        self.assertEqual(support.run_json(self.root, 'entry', '--choose', '1')['choice'], 1)
        self.assertTrue(support.run_json(self.root, 'show', 'status')['ok'])
    def test_cleanup_previews_by_default(self):
        support.mark_ready(self.root)
        p = support.run_json(self.root, 'cleanup')
        self.assertTrue(p['dry_run'])
        self.assertIn('prune', p)
    def test_cleanup_dry_run_does_not_refresh_search(self):
        support.mark_ready(self.root)
        p = support.run_json(self.root, 'cleanup', '--result-days', '2')
        self.assertTrue(p['dry_run'])
        self.assertNotIn('search', p)
        self.assertFalse((self.root / 'result' / '全库搜索.html').exists())
    def test_cleanup_apply_refreshes_search_after_result_prune(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}])
        support.mark_ready(self.root)
        old_date = self.models.date_minus_days(5)
        row = self.models.Item(id='old-page-1', source='bilibili', title='旧页面条目', summary='摘要', url='https://example.com/old-page-1', owner_id='1000001', published_at=support.at_local(old_date, 12))
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [row], support.at_local(old_date, 8), self.root)
        page_name = '%s-第1期.html' % old_date
        old_page = self.root / 'result' / page_name
        old_page.parent.mkdir(parents=True, exist_ok=True)
        old_page.write_text('old page', encoding='utf-8')
        self.assertTrue(self.search.refresh(self.root)['ok'])
        search_file = self.root / 'result' / '全库搜索.html'
        self.assertIn(urllib.parse.quote(page_name), search_file.read_text(encoding='utf-8-sig'))
        p = support.run_json(self.root, 'cleanup', '--apply', '--result-days', '2')
        self.assertTrue(p['search']['ok'], p)
        self.assertFalse(old_page.exists())
        self.assertEqual(p['results']['removed'], [page_name])
        data = search_file.read_text(encoding='utf-8-sig')
        self.assertTrue('旧页面条目' in data and '"pg":""' in data and urllib.parse.quote(page_name) not in data)
    def _holding_lock(self, argv, expected_msg):
        old_timeout = self.limits.LOCK_TIMEOUT_SECONDS
        self.limits.LOCK_TIMEOUT_SECONDS = 0.2
        lock = self.paths.FileLock(self.paths.lock_path(self.root), timeout=1.0)
        lock.acquire()
        out, err = io.StringIO(), io.StringIO()
        import cli
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            lock.release()
            self.limits.LOCK_TIMEOUT_SECONDS = old_timeout
        self.assertEqual(code, 2)
        self.assertIn(expected_msg, err.getvalue())
    def test_lock_contention_exits_2(self):
        self._holding_lock(['cleanup', '--apply'], '另一个任务正在运行')
    def test_entry_respects_lock(self):
        support.mark_ready(self.root)
        self._holding_lock(['entry', '--choose', '2'], '另一个任务正在运行')
        self.assertEqual(self.config.load_config(self.root)['onboarding']['choice'], 1)
    def test_doctor_runs(self):
        code, out, _ = support.run_cli(self.root, 'doctor', 'check', expect=None)
        self.assertIn('结论', out)
        self.assertIn(code, (0, 2))
    def test_schedule_quotes_root_with_spaces(self):
        import commands
        orig = self.paths.SKILL_ROOT
        spaced = self.root.parent / 'Doubao chats' / 'dailybrief'
        self.paths.SKILL_ROOT = spaced
        try:
            when, cron, schtasks, warnings = commands._schedule_commands(commands.config_mod.default_config())
        finally:
            self.paths.SKILL_ROOT = orig
        self.assertEqual(when, '08:00')
        self.assertIn(shlex.quote(str(spaced)), cron)
        self.assertIn('cli.py run', cron)
        self.assertIn('schtasks', schtasks)
        self.assertTrue(warnings and any('空格' in w for w in warnings))
    def test_list_text_uses_platform_python(self):
        payload = {'rows': [{'date': '2026-06-10', 'items': 2, 'subjects': 1, 'sources': ['B站']}], 'items': 2}
        text = self.cli_text._list_text('2026-06', payload)
        self.assertIn('scripts/cli.py search --refresh', text)
        self.assertEqual(self.cli_text._python_cmd(), 'python' if sys.platform == 'win32' else 'python3')
        self.assertIn(self.cli_text._python_cmd(), text)
    def test_time_error_returns_json_error(self):
        support.mark_ready(self.root)
        import cli
        orig = cli.search_mod.refresh
        cli.search_mod.refresh = lambda *a, **k: (_ for _ in ()).throw(self.models.TimeError('坏时间'))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = cli.main(['search', '--refresh', '--json'])
        finally:
            cli.search_mod.refresh = orig
        p = json.loads(out.getvalue())
        self.assertEqual((code, p['ok'], p['code']), (2, False, 'E_DB'))
        self.assertIn('坏时间', p['error'])
    def test_unexpected_error_is_structured(self):
        import cli
        orig = cli.doctor.check
        cli.doctor.check = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = cli.main(['doctor', 'check', '--json'])
        finally:
            cli.doctor.check = orig
        p = json.loads(out.getvalue())
        self.assertEqual((code, p['ok'], p['code']), (2, False, 'E_INTERNAL'))
        self.assertIn('内部错误', p['error'])
        self.assertIn('boom', p['error'])
    def test_search_refresh_blocked_by_menu(self):
        code, out, _ = support.run_cli(self.root, 'search', '--refresh')
        self.assertEqual(code, 0)
        self.assertIn('已加载 skill', out)
        self.assertFalse((self.root / 'result' / '全库搜索.html').exists())
    def test_search_refresh_allowed_after_choice(self):
        support.mark_ready(self.root)
        p = support.run_json(self.root, 'search', '--refresh')
        self.assertTrue(p['ok'])
        self.assertEqual(p['name'], '全库搜索.html')
        self.assertTrue((self.root / 'result' / '全库搜索.html').is_file())
    def test_fetch_unknown_subject_exits_2(self):
        support.mark_ready(self.root)
        p = support.run_json(self.root, 'fetch', '--subject', 'nope', expect=2)
        self.assertEqual((p['ok'], p['code']), (False, 'E_GATE'))
        self.assertIn('找不到', p['error'])
    def test_error_code_mapping(self):
        import cli
        cases = [(cli.CliError('x'), 'E_GATE'), (self.config.ConfigError('x'), 'E_CONFIG'), (cli.entry.EntryError('x'), 'E_ENTRY'), (cli.render.RenderError('x'), 'E_RENDER'), (cli.search_mod.SearchError('x'), 'E_SEARCH'), (cli.database.DatabaseError('x'), 'E_DB'), (cli.paths.PathError('x'), 'E_PATH'), (cli.fetch_mod.FetchError('x'), 'E_FETCH'), (self.models.TimeError('x'), 'E_DB'), (OSError('x'), 'E_PATH'), (RuntimeError('x'), 'E_INTERNAL')]
        for exc, expected in cases:
            self.assertEqual(cli._error_code(exc), expected, type(exc).__name__)
if __name__ == '__main__':
    unittest.main()
