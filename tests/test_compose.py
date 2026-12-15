import unittest
import support
item = support.make_item
class ComposeTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'bilibili', 'name': '另一位UP', 'uid': '1000002', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001']}])
        self.config = self.config_mod.load_config(self.root)
    def _view(self, date='2026-06-10', config=None):
        return self.compose.build_view(config or self.config, date, self.root)
    def _bili(self, rows, date='2026-06-10', hour=8):
        return self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', rows, support.at_local(date, hour), self.root)
    def test_empty_database_gives_empty_state(self):
        v = self._view()
        self.assertTrue(v['empty'])
        self.assertIsNone(v['hot'])
        self.assertEqual((v['unclassified'], v['zones']), ([], []))
        self.assertTrue(any(e['level'] == 'warn' for e in v['status']))
    def test_hot_is_fresh_on_page_date_and_stale_before(self):
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-09')], '2026-06-09')
        same = self._view('2026-06-09')
        self.assertFalse(same['hot']['stale'])
        self.assertEqual(same['hot']['date'], '2026-06-09')
        later = self._view('2026-06-10')
        self.assertTrue(later['hot']['stale'])
        self.assertEqual(later['hot']['date'], '2026-06-09')
        msgs = [e['text'] for e in later['status']]
        hi = next(i for i, t in enumerate(msgs) if '热榜今日未取到' in t)
        self.assertTrue(all('数据截至' in t for t in msgs[:hi]))
    def test_hot_is_absent_without_any_snapshot(self):
        self.assertIsNone(self._view()['hot'])
    def test_data_date_is_newest_used_snapshot(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-08')], '2026-06-08')
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-10')], '2026-06-10')
        v = self._view()
        self.assertEqual(v['data_date'], '2026-06-10')
        self.assertTrue(any('数据截至 2026-06-10' in e['text'] for e in v['status']))
    def test_zone_order_follows_config(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}], zones=[{'name': '乙区', 'members': ['bilibili:1000001']}, {'name': '甲区', 'members': ['bilibili:1000001']}])
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        self.assertEqual([z['name'] for z in self._view(config=self.config_mod.load_config(self.root))['zones']], ['乙区', '甲区'])
    def test_stale_person_is_reported_in_status(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-09')], '2026-06-09')
        v = self._view()
        msgs = [e['text'] for e in v['status']]
        self.assertTrue(any('今日未抓取' in t for t in msgs) and not any('今日未更新' in t for t in msgs))
        block = [b for z in v['zones'] for b in z['blocks'] if b['identity'] == 'bilibili:1000001'][0]
        self.assertEqual(block['freshness_state'], 'not_fetched')
    def test_build_view_scans_snapshots_once(self):
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-10')], '2026-06-10')
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        self.db.write_snapshot('bilibili', 'bilibili:1000002', '另一位UP', [item(self.models, 'b-0', 'bilibili', '2026-06-10', owner='1000002')], support.at_local('2026-06-10'), self.root)
        calls = {'n': 0}
        orig = self.db.scan_snapshots
        def counting(base=None):
            calls['n'] += 1
            return orig(base)
        self.db.scan_snapshots = counting
        try:
            v = self._view()
        finally:
            self.db.scan_snapshots = orig
        self.assertEqual((calls['n'], v['totals']['subjects']), (1, 2))
    def test_totals_count_unique_items(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'bilibili', 'name': '另一位UP', 'uid': '1000002', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001']}, {'name': '生活', 'members': ['bilibili:1000001']}])
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-10')], '2026-06-10')
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        v = self._view(config=self.config_mod.load_config(self.root))
        self.assertEqual((v['totals']['items'], v['totals']['subjects'], v['totals']['zones'], len(v['zones'])), (2, 1, 2, 2))
        self.assertEqual([z['blocks'][0]['identity'] for z in v['zones']], ['bilibili:1000001', 'bilibili:1000001'])
        self.assertEqual(len(self.compose.view_items(v)), 2)
    def test_block_keeps_all_items_for_detail(self):
        rows = [item(self.models, 'a-%d' % i, 'bilibili', '2026-06-10', 12 + i) for i in range(4)]
        self._bili(rows, hour=20, avatar_file='covers/avatar.jpg') if False else self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', rows, support.at_local('2026-06-10', 20), self.root, avatar_file='covers/avatar.jpg')
        v = self._view()
        b = [e for z in v['zones'] for e in z['blocks'] if e['identity'] == 'bilibili:1000001'][0]
        self.assertEqual((len(b['items']), b['total'], len(b['all_items']), b['new_count'], b['avatar_file'], v['totals']['items'], len(self.compose.view_items(v))), (2, 4, 4, 2, 'covers/avatar.jpg', 2, 2))
        self.assertEqual([e.id for e in b['all_items'][:2]], [e.id for e in b['items']])
    def test_ordered_blocks_and_view_items_include_detail_extras(self):
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-10', owner='')], '2026-06-10')
        self._bili([item(self.models, 'a-%d' % i, 'bilibili', '2026-06-10', 10 + i) for i in range(4)], hour=20)
        v = self._view()
        self.assertEqual([b['identity'] for b in self.compose.iter_ordered_blocks(v)], ['bilibili:1000001'])
        self.assertEqual([e.id for e in self.compose.view_items(v)], ['h-0', 'a-3', 'a-2'])
        detailed = [e.id for e in self.compose.view_items(v, include_detail=True)]
        self.assertEqual(detailed, ['h-0', 'a-3', 'a-2', 'a-1', 'a-0'])
        self.assertEqual(len(detailed), len(set(detailed)))
if __name__ == '__main__':
    unittest.main()
