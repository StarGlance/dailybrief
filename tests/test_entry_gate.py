from __future__ import annotations
import os
import unittest
import support
class EntryGateTest(support.SkillTest):
    def test_menu_text_is_the_reference_file(self):
        text = self.entry.menu_text(self.root)
        reference = (self.root / 'references' / 'menu.md').read_text(encoding='utf-8')
        self.assertEqual(text.strip(), reference.strip())
        self.assertEqual(text.count('｜'), 8)
    def test_fresh_install_is_blocked(self):
        decision = self.entry.gate(self.root)
        self.assertEqual(decision['status'], 'onboarding')
        self.assertTrue(decision['must_stop'])
        self.assertIn('已加载 skill', decision['menu'])
    def test_after_mark_only_it_waits_for_a_choice(self):
        self.entry.mark_only(self.root)
        decision = self.entry.gate(self.root)
        self.assertEqual(decision['status'], 'awaiting_choice')
        self.assertTrue(decision['must_stop'])
    def test_menu_forbids_search(self):
        onboarding = self.entry.gate(self.root)
        self.assertIn('search', onboarding['forbidden'])
        self.entry.mark_only(self.root)
        awaiting = self.entry.gate(self.root)
        self.assertIn('search', awaiting['forbidden'])
    def test_choose_unlocks(self):
        self.entry.mark_only(self.root)
        self.entry.choose(self.root, 1)
        decision = self.entry.gate(self.root)
        self.assertEqual(decision['status'], 'ready')
        self.assertFalse(decision['must_stop'])
    def test_force_needs_explicit_env(self):
        os.environ.pop('DAILYBRIEF_ALLOW_FORCE', None)
        self.assertTrue(self.entry.gate(self.root, force=True)['must_stop'])
        os.environ['DAILYBRIEF_ALLOW_FORCE'] = '1'
        try:
            decision = self.entry.gate(self.root, force=True)
        finally:
            os.environ.pop('DAILYBRIEF_ALLOW_FORCE', None)
        self.assertEqual(decision['status'], 'forced')
    def test_returning_user_is_rearmed_every_session(self):
        self.entry.mark_only(self.root)
        self.entry.choose(self.root, 2)
        self.assertFalse(self.entry.gate(self.root)['must_stop'])
        self.entry.mark_only(self.root)
        decision = self.entry.gate(self.root)
        self.assertEqual(decision['status'], 'awaiting_choice')
        self.assertTrue(decision['must_stop'])
        self.assertIn('fetch', decision['forbidden'])
        self.assertIn('run', decision['forbidden'])
    def test_stale_gate_expires_so_schedules_keep_running(self):
        self.entry.mark_only(self.root)
        config = self.mods['config'].load_config(self.root)
        config['onboarding']['awaiting_since'] = '2020-01-01T08:00:00+08:00'
        self.mods['config'].save_config(config, self.root)
        decision = self.entry.gate(self.root)
        self.assertEqual(decision['status'], 'ready')
        self.assertFalse(decision['must_stop'])
    def test_choice_range(self):
        self.entry.mark_only(self.root)
        chosen = self.entry.choose(self.root, 0)
        self.assertEqual(chosen['choice'], 8)
        self.assertFalse(chosen['awaiting_choice'])
        self.assertEqual(self.mods['config'].load_config(self.root)['onboarding']['choice'], 8)
        with self.assertRaises(self.mods['config'].ConfigError):
            self.entry.choose(self.root, 9)
        with self.assertRaises(self.mods['config'].ConfigError):
            self.entry.choose(self.root, -1)
if __name__ == '__main__':
    unittest.main()
