import unittest
import support
class ConfigTest(support.SkillTest):
    def test_defaults_are_complete(self):
        s = self.cfg.load_config(self.root)['settings']
        self.assertEqual((s['热榜条数'], s['每人条数'], s['保留天数'], s['封面'], s['未更新不显示封面'], s['定时.时间']), (10, 2, 30, True, False, '08:00'))
        self.assertEqual(self.cfg.load_config(self.root)['people'], [])
        self.assertFalse((self.root / 'config.json').exists())
    def test_bad_value_names_the_field(self):
        support.write_config(self.root, **{'每人条数': 99})
        with self.assertRaises(self.cfg.ConfigError) as ctx:
            self.cfg.load_config(self.root)
        self.assertIn('每人条数', str(ctx.exception))
    def test_bad_file_is_not_overwritten(self):
        path = support.write_config(self.root, **{'热榜条数': 99})
        before = path.read_text(encoding='utf-8')
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.load_config(self.root)
        self.assertEqual(path.read_text(encoding='utf-8'), before)
    def test_broken_json_is_reported(self):
        (self.root / 'config.json').write_text('{ not json', encoding='utf-8')
        with self.assertRaises(self.cfg.ConfigError) as ctx:
            self.cfg.load_config(self.root)
        self.assertIn('config.json', str(ctx.exception))
    def test_add_person_is_idempotent(self):
        c = self.cfg.load_config(self.root)
        self.assertEqual(self.cfg.add_person(c, 'bilibili', '甲', '1001')['action'], 'added')
        self.assertEqual(self.cfg.add_person(c, 'bilibili', '甲改名', '1001')['action'], 'updated')
        self.assertEqual((len(c['people']), c['people'][0]['name']), (1, '甲改名'))
        self.cfg.save_config(c)
        self.assertEqual(len(self.cfg.load_config(self.root)['people']), 1)
    def test_add_person_over_limit_notice(self):
        c = self.cfg.load_config(self.root)
        for i in range(30):
            self.assertNotIn('notice', self.cfg.add_person(c, 'bilibili', 'UP%d' % i, str(3000 + i)))
        info = self.cfg.add_person(c, 'bilibili', 'UP30', '3030')
        self.assertEqual(info['action'], 'added')
        self.assertIn('轮转', info['notice'])
        updated = self.cfg.add_person(c, 'bilibili', 'UP30改名', '3030')
        self.assertEqual(updated['action'], 'updated')
        self.assertNotIn('notice', updated)
    def test_rss_rename_keeps_identity(self):
        c = self.cfg.load_config(self.root)
        a = self.cfg.add_person(c, 'rss', '旧名字', '', 'https://example.com/feed')
        b = self.cfg.add_person(c, 'rss', '新名字', '', 'https://example.com/feed')
        self.assertEqual((a['identity'], b['identity'], len(c['people']), c['people'][0]['name']), (b['identity'], a['identity'], 1, '新名字'))
    def test_same_name_is_two_people(self):
        c = self.cfg.load_config(self.root)
        self.cfg.add_person(c, 'bilibili', '同名', '1001')
        self.cfg.add_person(c, 'bilibili', '同名', '1002')
        self.assertEqual({self.cfg.person_identity_of(p) for p in c['people']}, {'bilibili:1001', 'bilibili:1002'})
    def test_duplicate_identity_rejected(self):
        raw = self.cfg.default_config()
        raw['people'] = [{'platform': 'bilibili', 'name': '甲', 'uid': '1001', 'enabled': True}, {'platform': 'bilibili', 'name': '乙', 'uid': '1001', 'enabled': True}]
        with self.assertRaises(self.cfg.ConfigError) as ctx:
            self.cfg.validate_config(raw)
        self.assertIn('重复', str(ctx.exception))
    def test_rss_requires_https(self):
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.add_person(self.cfg.load_config(self.root), 'rss', '订阅', '', 'http://example.com/feed')
    def test_rss_identity_uses_normalized_url(self):
        c = self.cfg.load_config(self.root)
        self.cfg.add_person(c, 'rss', '订阅', '', 'https://example.com/feed?utm_source=x')
        p = c['people'][0]
        self.assertTrue(p['url'].startswith('https://example.com/feed'))
        self.assertNotIn('utm_source', p['url'])
    def test_zone_membership_and_cascade(self):
        c = self.cfg.load_config(self.root)
        self.cfg.add_person(c, 'bilibili', '甲', '1001')
        self.cfg.add_person(c, 'bilibili', '乙', '1002')
        self.cfg.add_zone(c, '科技', ['1001'])
        self.cfg.add_zone(c, '生活', ['1001', '1002'])
        self.cfg.save_config(c)
        loaded = self.cfg.load_config(self.root)
        self.assertEqual([z['name'] for z in loaded['zones']], ['科技', '生活'])
        self.assertEqual(loaded['zones'][1]['members'], ['bilibili:1001', 'bilibili:1002'])
        self.assertEqual(set(self.cfg.people_by_identity(loaded)), {'bilibili:1001', 'bilibili:1002'})
        self.cfg.remove_person(loaded, 'bilibili:1002')
        self.assertEqual(loaded['zones'][1]['members'], ['bilibili:1001'])
        self.cfg.save_config(loaded)
        self.assertEqual(len(self.cfg.load_config(self.root)['people']), 1)
    def test_unknown_zone_member_rejected(self):
        raw = self.cfg.default_config()
        raw['people'] = [{'platform': 'bilibili', 'name': '甲', 'uid': '1001', 'enabled': True}]
        raw['zones'] = [{'name': '科技', 'members': ['bilibili:9999']}]
        with self.assertRaises(self.cfg.ConfigError) as ctx:
            self.cfg.validate_config(raw)
        self.assertIn('成员', str(ctx.exception))
    def test_set_setting_coercion(self):
        c = self.cfg.load_config(self.root)
        self.cfg.set_setting(c, '每人条数', '3')
        self.assertEqual(c['settings']['每人条数'], 3)
        self.cfg.set_setting(c, '封面', '关')
        self.assertIs(c['settings']['封面'], False)
        for k, v in (('保留天数', '0'), ('不存在的键', '1'), ('定时.时间', '25:00')):
            with self.assertRaises(self.cfg.ConfigError):
                self.cfg.set_setting(c, k, v)
    def test_onboarding_state_machine(self):
        c = self.cfg.load_config(self.root)
        self.assertFalse(self.cfg.is_onboarded(c))
        self.cfg.mark_seen(c, awaiting_choice=True)
        self.assertTrue(self.cfg.is_onboarded(c) and self.cfg.needs_choice(c))
        self.cfg.choose(c, 1)
        self.assertFalse(self.cfg.needs_choice(c))
        self.assertEqual(c['onboarding']['choice'], 1)
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.choose(c, 9)
    def test_choose_zero_is_expand_all(self):
        c = self.cfg.load_config(self.root)
        self.cfg.mark_seen(c, awaiting_choice=True)
        self.assertEqual(self.cfg.choose(c, 0)['choice'], 8)
        self.assertEqual((c['onboarding']['choice'], self.cfg.needs_choice(c)), (8, False))
        self.assertEqual(self.cfg.choose(c, '0')['choice'], 8)
    def test_retention_bounds(self):
        raw = self.cfg.default_config()
        raw['settings']['保留天数'] = 3650
        self.assertEqual(self.cfg.validate_config(raw)['settings']['保留天数'], 3650)
        raw['settings']['保留天数'] = 3651
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.validate_config(raw)
        c = self.cfg.load_config(self.root)
        self.cfg.set_setting(c, '保留天数', 3650)
        self.assertEqual(c['settings']['保留天数'], 3650)
        with self.assertRaises(self.cfg.ConfigError):
            self.cfg.set_setting(c, '保留天数', 3651)
    def test_resolve_person_from_plain_uid(self):
        c = self.cfg.load_config(self.root)
        self.cfg.add_person(c, 'bilibili', '甲', '1001')
        self.cfg.add_person(c, 'rss', '订阅', '', 'https://example.com/feed')
        rss_id = self.cfg.person_identity_of([p for p in c['people'] if p['platform'] == 'rss'][0])
        self.assertEqual(self.cfg.resolve_person(c, uid='1001'), 'bilibili:1001')
        self.assertEqual(self.cfg.resolve_person(c, url='https://example.com/feed'), rss_id)
        self.assertEqual(self.cfg.resolve_person(c, name='甲'), 'bilibili:1001')
    def test_resolve_person_any_and_ambiguous_name(self):
        c = self.cfg.load_config(self.root)
        self.cfg.add_person(c, 'bilibili', '同名', '1001')
        self.cfg.add_person(c, 'bilibili', '同名', '1002')
        self.cfg.add_person(c, 'rss', '订阅', '', 'https://example.com/feed')
        people = self.cfg.people_by_identity(c)
        rss_id = 'rss:%s' % self.cfg.rss_feed_key('https://example.com/feed')
        for text, expected in (('bilibili:1001', 'bilibili:1001'), ('1002', 'bilibili:1002'), ('https://space.bilibili.com/1001', 'bilibili:1001'), ('https://example.com/feed', rss_id), ('订阅', rss_id), ('同名', ''), ('不存在', '')):
            self.assertEqual(self.cfg.resolve_person_any(c, text, people=people), expected, text)
        self.assertEqual(self.cfg.resolve_member(c, '1001', people=people), 'bilibili:1001')
        with self.assertRaises(self.cfg.ConfigError) as ctx:
            self.cfg.resolve_member(c, '同名', people=people)
        self.assertIn('2 个同名', str(ctx.exception))
if __name__ == '__main__':
    unittest.main()
