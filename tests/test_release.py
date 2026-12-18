import hashlib
import json
import sys
import unittest
import warnings
import zipfile
from unittest import mock
import support
def _sha(data):
    return hashlib.sha256(data).hexdigest()
def _extras(root):
    out = []
    for prefix in ('tests', 'tools', 'docs'):
        base = root / prefix
        if base.is_dir():
            for p in base.rglob('*'):
                if p.is_file():
                    rel = p.relative_to(root).as_posix()
                    parts = rel.split('/')
                    if '__pycache__' not in parts and not any(x.startswith('.tmp-') for x in parts):
                        out.append(rel)
    return sorted(out)
class ReleaseTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        support.run_script(self.root, 'tools/build_manifest.py')
        self.manifest = json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))
        self.zip_path = self.root / 'dist' / 'dailybrief-test.zip'
    def _pack(self, *extra, expect=0):
        return support.run_script(self.root, 'tools/pack.py', '--out', str(self.zip_path), *extra, expect=expect)
    def _verify(self, *extra, zip_path=None, expect=0):
        return support.run_script(self.root, 'tools/verify_release.py', '--zip', str(zip_path or self.zip_path), *extra, expect=expect)
    def _rewrite(self, mutate):
        tampered = self.zip_path.with_name('tampered.zip')
        with zipfile.ZipFile(str(self.zip_path)) as src:
            items = [(info, src.read(info.filename)) for info in src.infolist()]
        with zipfile.ZipFile(str(tampered), 'w', zipfile.ZIP_DEFLATED) as dst:
            for info, data in mutate(items):
                dst.writestr(info, data)
        return tampered
    def test_pack_builds_manifest_whitelist_zip(self):
        _, out, _ = self._pack()
        self.assertIn('packed=', out)
        extras = _extras(self.root)
        with zipfile.ZipFile(str(self.zip_path)) as archive:
            names = sorted(n for n in archive.namelist() if not n.endswith('/'))
            expected = sorted(['dailybrief/' + r['path'] for r in self.manifest['files']] + ['dailybrief/manifest.json'] + ['dailybrief/' + r for r in extras])
            self.assertEqual(names, expected)
            for row in self.manifest['files']:
                self.assertEqual(_sha(archive.read('dailybrief/' + row['path'])), row['sha256'], row['path'])
            for req in ('dailybrief/tests/run_tests.py', 'dailybrief/tools/pack.py', 'dailybrief/docs/review-response-7.0.0-beta.2.md', 'dailybrief/docs/porting-invariants.md'):
                self.assertIn(req, names)
    def test_pack_includes_tests_tools_docs(self):
        self._pack()
        with zipfile.ZipFile(str(self.zip_path)) as archive:
            names = set(archive.namelist())
        for req in ('dailybrief/tests/run_tests.py', 'dailybrief/tests/test_release.py', 'dailybrief/tools/pack.py', 'dailybrief/tools/verify_release.py', 'dailybrief/docs/review-response-7.0.0-beta.2.md', 'dailybrief/docs/porting-invariants.md'):
            self.assertIn(req, names)
    def test_pack_reports_extra_count(self):
        _, out, _ = self._pack()
        extras = _extras(self.root)
        self.assertIn('packed=%d manifest=1 extra=%d' % (len(self.manifest['files']) + len(extras), len(extras)), out)
        with zipfile.ZipFile(str(self.zip_path)) as archive:
            names = [n for n in archive.namelist() if not n.endswith('/')]
        self.assertEqual(len(names), len(self.manifest['files']) + 1 + len(extras))
    def test_pack_is_deterministic(self):
        self._pack()
        first = _sha(self.zip_path.read_bytes())
        self._pack()
        self.assertEqual(first, _sha(self.zip_path.read_bytes()))
    def test_pack_rejects_config_json(self):
        (self.root / 'config.json').write_text(json.dumps({'people': [{'platform': 'bilibili', 'uid': '1', 'name': 'x'}]}), encoding='utf-8')
        _, _, err = self._pack(expect=2)
        self.assertIn('config.json', err)
        self.assertFalse(self.zip_path.exists())
    def test_pack_allows_empty_runtime_dirs_but_rejects_files(self):
        self._pack()
        self.assertTrue(self.zip_path.exists())
        self.zip_path.unlink()
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'abc.jpg').write_bytes(b'x')
        _, _, err = self._pack(expect=2)
        self.assertIn('database/covers/abc.jpg', err)
        self.assertFalse(self.zip_path.exists())
    def test_pack_rejects_manifest_hash_mismatch(self):
        mp = self.root / 'manifest.json'
        m = json.loads(mp.read_text(encoding='utf-8'))
        [r for r in m['files'] if r['path'] == 'SKILL.md'][0]['sha256'] = '0' * 64
        with mp.open('w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(m, ensure_ascii=False, indent=2) + '\n')
        _, _, err = self._pack(expect=2)
        self.assertIn('SKILL.md', err)
        self.assertFalse(self.zip_path.exists())
    def test_verify_accepts_fresh_pack_and_tag(self):
        self._pack()
        version = (self.root / 'VERSION').read_text(encoding='utf-8').strip()
        self.assertIn('校验通过', self._verify('--tag', 'v' + version)[1])
    def test_verify_detects_trailing_bytes(self):
        self._pack()
        bad = self.zip_path.with_name('trailing.zip')
        bad.write_bytes(self.zip_path.read_bytes() + b'x')
        self.assertIn('多余数据', self._verify(zip_path=bad, expect=1)[1])
    def test_verify_rejects_zip_comment(self):
        self._pack()
        bad = self.zip_path.with_name('commented.zip')
        with zipfile.ZipFile(str(self.zip_path)) as src, zipfile.ZipFile(str(bad), 'w', zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                dst.writestr(info, src.read(info.filename))
            dst.comment = b'note'
        self.assertIn('注释', self._verify(zip_path=bad, expect=1)[1])
    def test_verify_sha256_anchor(self):
        self._pack()
        self.assertIn('校验通过', self._verify('--sha256', _sha(self.zip_path.read_bytes()))[1])
        self.assertIn('SHA-256', self._verify('--sha256', '0' * 64, expect=1)[1])
    def test_verify_reports_corrupt_compressed_data_without_traceback(self):
        self._pack()
        raw = bytearray(self.zip_path.read_bytes())
        with zipfile.ZipFile(str(self.zip_path)) as archive:
            info = archive.getinfo('dailybrief/README.md')
            h = info.header_offset
            start = h + 30 + int.from_bytes(raw[h + 26:h + 28], 'little') + int.from_bytes(raw[h + 28:h + 30], 'little')
            size = info.compress_size
        raw[start:start + size] = b'\xff' * size
        bad = self.zip_path.with_name('corrupt.zip')
        bad.write_bytes(bytes(raw))
        _, out, err = self._verify(zip_path=bad, expect=1)
        self.assertIn('zip 条目无法读取', out)
        self.assertNotIn('Traceback', out + err)
    def test_verify_turns_zlib_error_into_problem(self):
        self._pack()
        tools = str(support.SKILL_ROOT / 'tools')
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import verify_release
        with mock.patch.object(verify_release.zipfile.ZipFile, 'read', side_effect=verify_release.zlib.error('boom')):
            problems = verify_release._zip_problems(self.zip_path, {}, {}, '')
        self.assertTrue(any('zip 条目无法读取' in line for line in problems), problems)
    def test_verify_detects_tampered_file(self):
        self._pack()
        bad = self._rewrite(lambda items: [(i, b'tampered' if i.filename == 'dailybrief/SKILL.md' else d) for i, d in items])
        out = self._verify(zip_path=bad, expect=1)[1]
        self.assertIn('SKILL.md', out)
        self.assertIn('哈希', out)
    def test_verify_detects_missing_and_extra_files(self):
        self._pack()
        missing = self._rewrite(lambda items: [(i, d) for i, d in items if i.filename != 'dailybrief/README.md'])
        self.assertIn('缺少 manifest 文件：README.md', self._verify(zip_path=missing, expect=1)[1])
        extra = self._rewrite(lambda items: items + [(zipfile.ZipInfo('dailybrief/extra.txt'), b'x')])
        self.assertIn('清单外文件', self._verify(zip_path=extra, expect=1)[1])
    def test_verify_rejects_forbidden_under_extra_prefix(self):
        self._pack()
        bad = self._rewrite(lambda items: items + [(zipfile.ZipInfo('dailybrief/tests/__pycache__/x.pyc'), b'x')])
        out = self._verify(zip_path=bad, expect=1)[1]
        self.assertIn('禁止文件', out)
        self.assertIn('__pycache__', out)
    def test_verify_detects_duplicate_entries(self):
        self._pack()
        def dup(items):
            return items + [x for x in items if x[0].filename == 'dailybrief/README.md']
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            bad = self._rewrite(dup)
        self.assertIn('重复条目', self._verify(zip_path=bad, expect=1)[1])
    def test_verify_detects_manifest_mismatch_inside_zip(self):
        self._pack()
        bad = self._rewrite(lambda items: [(i, b'{}' if i.filename == 'dailybrief/manifest.json' else d) for i, d in items])
        self.assertIn('manifest.json 与根目录不一致', self._verify(zip_path=bad, expect=1)[1])
    def test_verify_detects_tag_and_count_mismatch(self):
        self._pack()
        self.assertIn('tag v9.9.9', self._verify('--tag', 'v9.9.9', expect=1)[1])
        mp = self.root / 'manifest.json'
        m = json.loads(mp.read_text(encoding='utf-8'))
        m['file_count'] = 1
        with mp.open('w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(m, ensure_ascii=False, indent=2) + '\n')
        self.assertIn('file_count', self._verify(expect=1)[1])
    def test_manifest_is_lf_and_stable(self):
        before = (self.root / 'manifest.json').read_bytes()
        self.assertNotIn(b'\r', before)
        support.run_script(self.root, 'tools/build_manifest.py')
        self.assertEqual(before, (self.root / 'manifest.json').read_bytes())
    def test_pack_ignores_root_git_but_rejects_nested_git_and_pycache(self):
        git = self.root / '.git'
        git.mkdir()
        (git / 'HEAD').write_text('ref: refs/heads/main', encoding='utf-8')
        (git / 'objects').mkdir()
        (git / 'objects' / 'pack').write_bytes(b'x')
        _, out, _ = self._pack(expect=0)
        self.assertIn('packed=', out)
        with zipfile.ZipFile(str(self.zip_path)) as archive:
            names = archive.namelist()
        self.assertFalse(any((part := name.split('/')) and '.git' in part for name in names))
        self.zip_path.unlink()
        nested = self.root / 'tests' / '.git'
        nested.mkdir()
        (nested / 'config').write_text('x', encoding='utf-8')
        _, _, err = self._pack(expect=2)
        self.assertIn('.git', err)
        self.assertFalse(self.zip_path.exists())
        (nested / 'config').unlink()
        nested.rmdir()
        cache = self.root / 'scripts' / '__pycache__'
        cache.mkdir()
        (cache / 'x.pyc').write_bytes(b'x')
        _, _, err = self._pack(expect=2)
        self.assertIn('__pycache__', err)
        self.assertFalse(self.zip_path.exists())
if __name__ == '__main__':
    unittest.main()
