"""Exercise the subscription catalog without internet access or a production database."""
from pathlib import Path
import tempfile
import unittest

from store import Library
import watch


FULL = {
    '01': 'epmc-science epmc-drug arxiv-science xtalpi cde nature-mi',
    '02': 'openai deepmind qwen deepseek nvidia',
    '03': 'arxiv-agent cs-ai cs-cl hf-blog ms-research',
    '04': 'epmc-imaging arxiv-imaging cs-cv nature-med',
    '05': 'epmc-ecg arxiv-ecg trials-ecg nature-med',
    '06': 'epmc-cell arxiv-cell nature-med',
    '07': 'trials-trial epmc-trial nature-med',
    '08': 'epmc-protein arxiv-protein',
}


class TemplateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Library(Path(folder.name) / 'test.sqlite3')

    def profile(self):
        with self.library.connect() as db:
            return watch.profile(self.library, db)

    def save(self, config):
        with self.library.connect() as db:
            return watch.save_profile(self.library, db, config)

    def request(self, key='01', purpose='brief', mode='replace', action='apply', revision=None):
        with self.library.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if revision is None:
                revision = watch.profile(self.library, db)['revision']
            return watch.change_bundle(self.library, db, {
                'revision': revision, 'id': key, 'purpose': purpose, 'mode': mode, 'action': action})

    def test_templates_and_quick_start(self):
        self.assertEqual(set(watch.BUNDLES), set(FULL))
        for key, ids in FULL.items():
            with self.subTest(bundle=key):
                before = self.profile()
                preview = self.request(key, 'full', action='preview')
                self.assertEqual(before, self.profile())
                saved = self.request(key, 'full')
                self.assertEqual((len(saved['topics']), len(saved['channels'])), (11, 51))
                self.assertEqual({c['id'] for c in watch.plan(saved)}, set(ids.split()))
                self.assertEqual(preview['after'], len(ids.split()))
                self.assertCountEqual(preview['selected'], [c['name'] for c in watch.plan(saved)])
                brief = {c['id'] for c in watch.plan(self.request(key))}
                self.assertTrue(2 <= len(brief) <= 4)
                self.assertTrue(brief <= set(ids.split()))
                example = watch.BUNDLES[key]['example']
                self.assertTrue(example['reason'] and example['url'].startswith('https://'))
                self.assertRegex(example['day'], r'^\d{4}-\d{2}-\d{2}$')

    def test_merge_replace_and_restore(self):
        saved = self.request('04', 'full')
        saved['filters']['exclude'] = ['招聘']
        saved['organization']['name'] = '测试机构'
        saved['channels'].append(dict(saved['channels'][0], id='bookmark', type='bookmark',
                                      url='https://example.org/test', enabled=True))
        saved['topics'][0]['keywords'] = ['用户修改的关键词']
        saved = self.save(saved)
        plan = self.request('05', 'full', 'merge', 'preview')
        self.assertEqual((plan['before'], plan['after'], plan['paused']), (4, 7, []))
        merged = self.request('05', 'full', 'merge')
        self.assertEqual(len(list(watch.plan(merged))), 7)
        preview = self.request('08', action='preview')
        self.assertEqual(len(preview['paused']), 7)
        replaced = self.request('08')
        self.assertEqual(saved['filters'], replaced['filters'])
        self.assertEqual(saved['organization'], replaced['organization'])
        self.assertEqual(saved['channels'][-1], replaced['channels'][-1])
        self.assertEqual(saved['topics'][0]['keywords'], replaced['topics'][0]['keywords'])
        self.assertEqual(self.request(action='undo'), dict(merged, revision=replaced['revision'] + 1))
        with self.assertRaises(watch.ProfileConflict):
            self.request(action='undo')

    def test_stale_revision_invalid_id_and_expired_restore(self):
        self.request()
        for action in ('preview', 'apply', 'undo'):
            with self.assertRaises(watch.ProfileConflict):
                self.request(revision=0, action=action)
        with self.assertRaises(ValueError):
            self.request(key='09')
        self.save(self.profile())
        with self.assertRaises(watch.ProfileConflict):
            self.request(action='undo')
        with self.library.connect() as db:
            self.assertIsNone(self.library.setting(db, watch.BUNDLE_UNDO))

    def test_undo_first_and_prior_trial_category(self):
        self.request('07', mode='merge')
        initial = self.request(action='undo')
        with self.library.connect() as db:
            self.assertTrue(watch.needs_setup(self.library, db, initial))
        trial = next(c for c in initial['channels'] if c['type'] == 'trials')
        trial['tier'] = '监管原文'
        self.assertTrue(all(c['tier'] == '试验登记' for c in self.save(initial)['channels'] if c['type'] == 'trials'))

    def test_collision_does_not_enable_private_feed(self):
        current = self.profile()
        source = next(c for c in current['channels'] if c['id'] == 'openai')
        source.update(url='https://example.org/personal-feed', enabled=False)
        self.save(current)
        updated = self.request('02')
        self.assertIn('https://api-docs.deepseek.com/zh-cn/updates/',
                      [c['url'] for c in self.request('02', 'full')['channels'] if c['enabled']])
        self.assertNotIn(source['url'], {c['url'] for c in watch.plan(updated)})
        self.assertIn('https://openai.com/news/rss.xml', {c['url'] for c in watch.plan(updated)})
        self.assertIn(source['url'], {c['url'] for c in updated['channels']})


if __name__ == '__main__':
    unittest.main()
