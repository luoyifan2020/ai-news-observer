import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import collect
from store import Library
import watch


DAY = '2025-04-29'
FILTERS = {'include': ['Agent', '智能体'], 'exclude': ['招聘', 'sponsored']}


def article(title, summary='', day=DAY):
    return {'title': title, 'url': 'https://example.org/item', 'summary': summary, 'event_day': day}


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Library(Path(folder.name) / 'test.sqlite3')

    def test_migrate_and_save(self):
        with self.library.connect() as db:
            profile = watch.profile(self.library, db)
            profile.pop('filters')
            self.library.set_setting(db, watch.SETTING, profile)
            current = watch.profile(self.library, db)
            self.assertEqual(current['filters'], {'include': [], 'exclude': []})
            current['filters'] = {'include': [' Agent ', 'agent', '智能体'], 'exclude': FILTERS['exclude']}
            saved = watch.save_profile(self.library, db, current)
            self.assertEqual(saved['filters'], FILTERS)
            self.assertEqual(len(list(watch.plan(saved))), 33)
            self.assertTrue(all(c['filters'] == FILTERS for c in watch.plan(saved)))
            with self.assertRaises(watch.ProfileConflict):
                watch.save_profile(self.library, db, current)
            saved.pop('filters')
            self.assertEqual(watch.save_profile(self.library, db, saved)['filters'], FILTERS)

    def test_invalid_import_keeps_profile(self):
        with self.library.connect() as db:
            current = watch.profile(self.library, db)
            for invalid in (None, {}, {'include': ['x'] * 31, 'exclude': []}):
                with self.assertRaises(ValueError):
                    watch.save_profile(self.library, db, {**current, 'filters': invalid})
            invalid = copy.deepcopy(current)
            invalid['channels'][0]['topic'] = 'unknown'
            with self.assertRaises(ValueError):
                watch.save_profile(self.library, db, invalid)
            self.assertEqual(watch.profile(self.library, db), current)

    def test_source_and_topic_switches(self):
        with self.library.connect() as db:
            profile = copy.deepcopy(watch.profile(self.library, db))
        for t in profile['topics']:
            t['enabled'] = t['id'] == 'companies'
        for c in profile['channels']:
            c['enabled'] = c['id'] in {'qwen', 'openai', 'trials-health'}
        self.assertEqual({c['id'] for c in watch.plan(profile)}, {'qwen', 'openai'})

    def test_filter_before_limit_and_exclusions_win(self):
        rows = [article('Reagent')] * 35 + [article('Agent 招聘'), article('新智能体', 'Sponsored')]
        rows += [article('AGENT'), article('新闻', '智能体更新'), article('Agent', day=None)]
        stats = {}
        result = collect.select_records(rows, DAY, DAY, filters=FILTERS, stats=stats)
        self.assertEqual(result, rows[-3:-1])
        self.assertEqual(stats['filtered'], 37)
        self.assertEqual(len(collect.select_records(rows, DAY, DAY)), 30)

    @patch('collect.read_feed')
    def test_whole_feed_and_undated(self, read_feed):
        read_feed.return_value = {'items': [article('无关'), article('智能体发布', day=None)]}
        with self.library.connect() as db:
            channel = next(c for c in watch.plan(watch.profile(self.library, db)) if c['id'] == 'openai')
        result, rows = collect.poll_channel({**channel, 'filters': FILTERS}, DAY, DAY)
        self.assertEqual((result['hits'], result['filtered']), (1, 1))
        self.assertEqual(rows[0]['title'], '智能体发布')

    @patch('collect.europe_pmc')
    def test_api_results(self, reader):
        reader.return_value = [article('AGENT'), article('Agent 招聘')]
        with self.library.connect() as db:
            channel = next(c for c in watch.plan(watch.profile(self.library, db)) if c['type'] == 'literature')
        result, rows = collect.poll_channel({**channel, 'filters': FILTERS}, DAY, DAY)
        self.assertEqual((result['hits'], result['filtered']), (1, 1))
        self.assertEqual(rows[0]['title'], 'AGENT')
