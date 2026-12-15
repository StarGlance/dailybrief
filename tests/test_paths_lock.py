from __future__ import annotations
import unittest
import support
class PathsTest(support.SkillTest):
    def test_safe_component_accepts_plain_names(self):
        self.assertEqual(self.paths.safe_component('1000001'), '1000001')
        self.assertEqual(self.paths.safe_component('example-com-1a2b3c4d'), 'example-com-1a2b3c4d')
    def test_safe_component_rejects_unsafe_names(self):
        for bad in ('..', '.', 'a/b', 'a\\\\b', 'x:y', 'con', 'name.', 'name ', '', 'a' * 200):
            with self.assertRaises(self.paths.PathError, msg=bad):
                self.paths.safe_component(bad)
    def test_atomic_write_replaces_and_leaves_no_temp(self):
        target = self.root / 'database' / 'demo.txt'
        self.paths.atomic_write_text(target, '第一版')
        self.assertEqual(target.read_text(encoding='utf-8'), '第一版')
        self.paths.atomic_write_text(target, '第二版')
        self.assertEqual(target.read_text(encoding='utf-8'), '第二版')
        leftovers = [item.name for item in target.parent.iterdir() if item.name.startswith('.')]
        self.assertEqual(leftovers, [])
    def test_read_json_missing_returns_default(self):
        data = self.paths.read_json(self.root / 'nope.json', default={'a': 1})
        self.assertEqual(data, {'a': 1})
    def test_read_json_rejects_broken_file(self):
        path = self.root / 'broken.json'
        path.write_text('[]', encoding='utf-8')
        with self.assertRaises(self.paths.PathError):
            self.paths.read_json(path)
    def test_lock_is_exclusive(self):
        lock_path = self.root / 'test.lock'
        first = self.paths.FileLock(lock_path, timeout=1.0)
        first.acquire()
        second = self.paths.FileLock(lock_path, timeout=0.2)
        with self.assertRaises(self.paths.LockTimeout):
            second.acquire()
        first.release()
        third = self.paths.FileLock(lock_path, timeout=1.0)
        with third:
            self.assertTrue(lock_path.exists())
    def test_date_and_snapshot_names(self):
        self.assertEqual(self.paths.validate_date_name('2026-12-14'), '2026-12-14')
        for bad in ('2026-13-01', '2026-1-1', '../../etc', '2026-12-14/../x'):
            with self.assertRaises(self.paths.PathError, msg=bad):
                self.paths.validate_date_name(bad)
        self.assertEqual(self.paths.validate_snapshot_name('001.json'), '001.json')
        for bad in ('1.json', '001.txt', '../001.json'):
            with self.assertRaises(self.paths.PathError, msg=bad):
                self.paths.validate_snapshot_name(bad)
if __name__ == '__main__':
    unittest.main()
