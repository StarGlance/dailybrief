import unittest
import support
item = support.make_item
class NewAndBlocksTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        self._config(zones=[{'name': '科技', 'members': ['bilibili:1000001']}])
    def _config(self, zones, **settings):
        people = [{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'bilibili', 'name': '另一位UP', 'uid': '1000002', 'enabled': True}]
        support.write_config(self.root, people=people, zones=zones, **settings)
        self.config = self.config_mod.load_config(self.root)
    def _bili(self, rows, date='2026-06-10', hour=8):
        return self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', rows, support.at_local(date, hour), self.root)
    def _view(self, date='2026-06-10'):
        return self.compose.build_view(self.config, date, self.root)
    def _block(self, view, identity='bilibili:1000001'):
        for zone in view['zones']:
            for b in zone['blocks']:
                if b['identity'] == identity:
                    return b
        return next((b for b in view['unclassified'] if b['identity'] == identity), None)
    def test_new_badge_only_for_unseen_items(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-09', 12), item(self.models, 'a-1', 'bilibili', '2026-06-09', 13)], '2026-06-09')
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-09', 12), item(self.models, 'a-1', 'bilibili', '2026-06-09', 13), item(self.models, 'c-0', 'bilibili', '2026-06-10', 12)], '2026-06-10')
        b = self._block(self._view())
        self.assertEqual([e.id for e in b['items']], ['c-0', 'a-1'])
        self.assertTrue(b['items'][0].is_new and not b['items'][1].is_new)
    def test_guid_drift_same_url_is_not_new(self):
        first = self.models.Item(id=self.models.stable_id('bilibili', 'g1', 'https://example.com/p/1', '同一篇'), source='bilibili', title='同一篇', url='https://example.com/p/1', native_id='g1', owner_id='1000001', published_at=support.at_local('2026-06-09', 12))
        second = self.models.Item(id=self.models.stable_id('bilibili', 'g2', 'https://example.com/p/1', '同一篇'), source='bilibili', title='同一篇', url='https://example.com/p/1', native_id='g2', owner_id='1000001', published_at=support.at_local('2026-06-10', 12))
        self.assertNotEqual(first.id, second.id)
        self._bili([first], '2026-06-09')
        self._bili([second], '2026-06-10')
        b = self._block(self._view())
        self.assertEqual([e.id for e in b['items']], [second.id])
        self.assertFalse(b['items'][0].is_new)
    def test_reappear_after_retention_is_new(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-05-01', 12)], '2026-05-01')
        self.db.prune(30, self.root, dry_run=False)
        self.assertFalse((self.root / 'database' / 'up主' / '1000001' / '2026-05-01').exists())
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10', 12)])
        self.assertTrue(self._block(self._view())['items'][0].is_new)
    def test_hot_is_never_marked_new(self):
        rows = [item(self.models, 'h-0', 'douyin_hot', '2026-06-09', 9)]
        support.seed_hot_snapshot(self.db, self.root, rows, '2026-06-09')
        support.seed_hot_snapshot(self.db, self.root, rows, '2026-06-10')
        self.assertTrue(all(not e.is_new for e in self._view()['hot']['items']))
    def test_person_can_appear_in_two_zones(self):
        self._config(zones=[{'name': '科技', 'members': ['bilibili:1000001']}, {'name': '生活', 'members': ['bilibili:1000001']}])
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        v = self._view()
        self.assertEqual([z['name'] for z in v['zones']], ['科技', '生活'])
        self.assertTrue(all(z['blocks'][0]['identity'] == 'bilibili:1000001' for z in v['zones']))
        self.assertEqual((len(v['blocks']), v['unclassified']), (1, []))
    def test_unclassified_holds_people_without_zone(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        self.db.write_snapshot('bilibili', 'bilibili:1000002', '另一位UP', [item(self.models, 'b-0', 'bilibili', '2026-06-10', owner='1000002')], support.at_local('2026-06-10'), self.root)
        self.assertEqual([b['identity'] for b in self._view()['unclassified']], ['bilibili:1000002'])
    def test_stale_snapshot_hides_covers(self):
        self._config(zones=[], **{'未更新不显示封面': True})
        same = [item(self.models, 'a-0', 'bilibili', '2026-06-09'), item(self.models, 'a-1', 'bilibili', '2026-06-09', 13)]
        self._bili(same, '2026-06-09')
        self._bili(same, '2026-06-10')
        b = self._block(self._view())
        self.assertEqual((b['freshness_state'], b['stale'], b['hide_cover'], b['freshness']), ('unchanged', True, True, '没有更新'))
        self.assertTrue(all(e.hide_cover for e in b['items']))
    def test_stale_covers_shown_when_switch_is_off(self):
        self._config(zones=[], **{'未更新不显示封面': False})
        same = [item(self.models, 'a-0', 'bilibili', '2026-06-09')]
        self._bili(same, '2026-06-09')
        self._bili(same, '2026-06-10')
        b = self._block(self._view())
        self.assertEqual((b['freshness_state'], b['stale'], b['hide_cover']), ('unchanged', True, False))
    def test_no_baseline_is_not_stale(self):
        self._config(zones=[], **{'未更新不显示封面': True})
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10')])
        b = self._block(self._view())
        self.assertEqual((b['freshness_state'], b['stale'], b['hide_cover']), ('fresh', False, False))
    def test_not_fetched_today_is_not_labeled_no_update(self):
        self._config(zones=[], **{'未更新不显示封面': True})
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-09')], '2026-06-09')
        v = self._view()
        b = self._block(v)
        self.assertEqual((b['freshness_state'], b['stale'], b['hide_cover'], b['freshness']), ('not_fetched', False, False, '数据截至 06-09 · 今日未抓取'))
        self.assertTrue(all(not e.hide_cover for e in b['items']))
        self.assertTrue(any('今日未抓取' in e['text'] and '今日未更新' not in e['text'] for e in v['status']))
    def test_old_publish_dates_are_not_filtered(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2020-01-01')])
        self.assertEqual([e.id for e in self._block(self._view())['items']], ['a-0'])
    def test_per_person_limit(self):
        self._config(zones=[], **{'每人条数': 1})
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10', 10), item(self.models, 'a-1', 'bilibili', '2026-06-10', 11)])
        self.assertEqual([e.id for e in self._block(self._view())['items']], ['a-1'])
    def test_freshness_label(self):
        self._bili([item(self.models, 'a-0', 'bilibili', '2026-06-10', 9)])
        self.assertTrue(self._block(self._view())['freshness'].startswith('最新更新'))
if __name__ == '__main__':
    unittest.main()
