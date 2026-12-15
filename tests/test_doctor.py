from __future__ import annotations
import json
import unittest
import support
class DoctorTest(support.SkillTest):
    def _manifest(self):
        support.run_script(self.root, 'tools/build_manifest.py')
        return json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))
    def test_manifest_covers_production_files_only(self):
        manifest = self._manifest()
        self.assertEqual(manifest['version'], (self.root / 'VERSION').read_text(encoding='utf-8').strip())
        paths = [row['path'] for row in manifest['files']]
        self.assertEqual(manifest['file_count'], len(paths))
        self.assertEqual(manifest['file_count'], 38)
        for expected in ('scripts/cli.py', 'scripts/commands.py', 'scripts/cli_text.py', 'scripts/media.py', 'scripts/safe_http.py', 'assets/template/page.html', 'assets/template/ui.js', 'references/menu.md', 'SKILL.md'):
            self.assertIn(expected, paths)
        for removed in ('assets/template/layout.js', '.github/workflows/test.yml', '.gitattributes', '.gitignore'):
            self.assertNotIn(removed, paths)
        self.assertFalse([path for path in paths if path.startswith('tests/')])
        self.assertFalse([path for path in paths if path.startswith('tools/')])
        self.assertFalse([path for path in paths if path.startswith('database/')])
        self.assertFalse([path for path in paths if path.startswith('result/')])
    def test_doctor_is_green_after_manifest(self):
        self._manifest()
        payload = support.run_json(self.root, 'doctor', 'check')
        self.assertTrue(payload['ok'], payload)
        names = [row['name'] for row in payload['checks']]
        for name in ('python', 'version', 'versions', 'config', 'write', 'database', 'snapshots', 'templates', 'manifest'):
            self.assertIn(name, names)
        snapshots_check = [row for row in payload['checks'] if row['name'] == 'snapshots'][0]
        self.assertTrue(snapshots_check['ok'])
        self.assertIn('暂无快照', snapshots_check['detail'])
    def test_corrupt_snapshot_is_detected(self):
        self._manifest()
        mods = support.import_scripts(self.root)
        models = mods['models']
        db = mods['database']
        items = [models.Item(id='x-1', source='bilibili', title='标题一', url='https://example.com/1', owner_id='1000001', published_at=support.at_local('2026-06-10')), models.Item(id='x-2', source='bilibili', title='标题二', url='https://example.com/2', owner_id='1000001', published_at=support.at_local('2026-06-10'))]
        written = db.write_snapshot('bilibili', 'bilibili:1000001', 'UP', items, support.at_local('2026-06-10'), self.root)
        payload = json.loads(written['path'].read_text(encoding='utf-8'))
        payload['items'][0]['title'] = ''
        payload['items'][1]['published_at'] = '乱码时间'
        written['path'].write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        result = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(result['ok'])
        check = [row for row in result['checks'] if row['name'] == 'snapshots'][0]
        self.assertFalse(check['ok'])
        self.assertIn('title', check['detail'])
        self.assertIn('published_at', check['detail'])
        self.assertIn('重新 fetch', check['fix'])
    def test_empty_published_at_is_allowed(self):
        self._manifest()
        mods = support.import_scripts(self.root)
        models = mods['models']
        db = mods['database']
        items = [models.Item(id='no-date-1', source='rss', title='无日期订阅条目', url='https://example.com/no-date', owner_id='rss:demo-12345678', published_at='')]
        db.write_snapshot('rss', 'rss:demo-12345678', '订阅', items, support.at_local('2026-06-10'), self.root)
        payload = support.run_json(self.root, 'doctor', 'check')
        self.assertTrue(payload['ok'], payload)
        snapshots_check = [row for row in payload['checks'] if row['name'] == 'snapshots'][0]
        self.assertTrue(snapshots_check['ok'])
    def test_avatar_file_old_snapshots_allowed_and_shape_checked(self):
        self._manifest()
        mods = support.import_scripts(self.root)
        models = mods['models']
        db = mods['database']
        items = [models.Item(id='avatar-1', source='bilibili', title='带头像', url='https://example.com/a', owner_id='1000001', published_at=support.at_local('2026-06-10'))]
        written = db.write_snapshot('bilibili', 'bilibili:1000001', 'UP', items, support.at_local('2026-06-10'), self.root, avatar_file='covers/avatar.jpg')
        payload = support.run_json(self.root, 'doctor', 'check')
        self.assertTrue(payload['ok'], payload)
        snapshot = json.loads(written['path'].read_text(encoding='utf-8'))
        snapshot['avatar_file'] = '../outside.jpg'
        written['path'].write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
        bad = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(bad['ok'])
        check = [row for row in bad['checks'] if row['name'] == 'snapshots'][0]
        self.assertFalse(check['ok'])
        self.assertIn('avatar_file', check['detail'])
    def test_version_mismatch_is_detected(self):
        self._manifest()
        skill = self.root / 'SKILL.md'
        version = (self.root / 'VERSION').read_text(encoding='utf-8').strip()
        skill.write_text(skill.read_text(encoding='utf-8').replace('version: "%s"' % version, 'version: "0.0.0"'), encoding='utf-8')
        payload = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(payload['ok'])
        versions_check = [row for row in payload['checks'] if row['name'] == 'versions'][0]
        self.assertFalse(versions_check['ok'])
        self.assertIn('SKILL.md', versions_check['detail'])
    def test_tampered_template_is_detected(self):
        self._manifest()
        template = self.root / 'assets' / 'template' / 'style.css'
        template.write_text(template.read_text(encoding='utf-8') + '\n/* tampered */\n', encoding='utf-8')
        payload = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(payload['ok'])
        manifest_check = [row for row in payload['checks'] if row['name'] == 'manifest'][0]
        self.assertFalse(manifest_check['ok'])
        self.assertIn('style.css', manifest_check['detail'])
    def test_menu_missing_item_is_detected(self):
        self._manifest()
        menu = self.root / 'references' / 'menu.md'
        lines = [line for line in menu.read_text(encoding='utf-8').splitlines() if not line.startswith('5｜')]
        menu.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        payload = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(payload['ok'])
        menu_check = [row for row in payload['checks'] if row['name'] == 'menu'][0]
        self.assertFalse(menu_check['ok'])
        self.assertIn('5', menu_check['detail'])
        self.assertIn('fix', menu_check)
    def test_broken_config_is_detected(self):
        self._manifest()
        (self.root / 'config.json').write_text('{ broken', encoding='utf-8')
        payload = support.run_json(self.root, 'doctor', 'check', expect=2)
        self.assertFalse(payload['ok'])
        config_check = [row for row in payload['checks'] if row['name'] == 'config'][0]
        self.assertFalse(config_check['ok'])
if __name__ == '__main__':
    unittest.main()
