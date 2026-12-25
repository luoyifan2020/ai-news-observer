"""Offline fixtures for pagination, recovery and provenance. No live credentials or downloads."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import collect
from events import refresh_groups
from store import Library, prepare_news, today, upsert_news
import watch
from workflow import Workflow, make_report, report_markdown


DAY = today()


def pmc(i):
    return {'id': str(i), 'source': 'MED', 'title': f'AI for drug discovery {i}',
            'doi': f'10.1234/test-{i}', 'firstPublicationDate': DAY, 'journalTitle': 'Example Journal'}


def pmc_page(indices, total, token=None):
    return json.dumps({'resultList': {'result': [pmc(i) for i in indices]},
                       'hitCount': total, 'nextCursorMark': token}).encode()


def trials_page(indices, total, token=None):
    return json.dumps({'studies': [{'protocolSection': {
        'identificationModule': {'nctId': f'NCT{i:08d}', 'briefTitle': 'AI for clinical validation'},
        'statusModule': {'lastUpdatePostDateStruct': {'date': DAY}}}} for i in indices],
        'totalCount': total, 'nextPageToken': token}).encode()


def arxiv_page(indices, total, version=1, doi=''):
    entries = ''.join(f'<entry><id>http://arxiv.org/abs/2401.{i:05d}v{version}</id>'
                      f'<title>Scientific discovery {i}</title><published>{DAY}T00:00:00Z</published>'
                      f'<a:doi>{doi}</a:doi></entry>' for i in indices)
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:a="http://arxiv.org/schemas/atom" '
            f'xmlns:o="http://a9.com/-/spec/opensearch/1.1/"><o:totalResults>{total}</o:totalResults>'
            f'{entries}</feed>').encode()


class CollectionV2Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Library(Path(folder.name) / 'test.sqlite3')
        with self.library.connect() as db:
            self.channels = {c['id']: c for c in watch.plan(watch.profile(self.library, db))}

    def run_channels(self, *channels):
        with patch('watch.plan', return_value=channels):
            return collect.collect(self.library, days=1)

    @patch('collect.download')
    def test_21_results_per_api(self, fetch):
        for name, fixture, key, token in (
                ('epmc-drug', pmc_page, 'cursorMark', 'cursor2'),
                ('trials-health', trials_page, 'pageToken', 'page2'),
                ('arxiv-science', arxiv_page, 'start', 20)):
            with self.subTest(channel=name):
                fetch.reset_mock()
                first = fixture(range(20), 21) if key == 'start' else fixture(range(20), 21, token)
                fetch.side_effect = [first, fixture([20], 21)]
                result = self.run_channels(self.channels[name])
                self.assertEqual((result['added'], result['success'], result['limited']), (21, 1, 0))
                self.assertEqual(fetch.call_args.args[1][key], token)
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(result['channels'][0]['pages'], 2)
        with self.library.connect() as db:
            trials = self.library.find_news(db, tier='试验登记', grouped=True)
            self.assertEqual(trials['total'], 21)
            self.assertTrue(trials['items'][0]['identifier'].startswith('NCT'))
            self.assertEqual(self.library.find_news(db, tier='监管原文')['total'], 0)

    @patch('collect.download')
    def test_duplicate_across_pages_and_channels(self, fetch):
        fetch.side_effect = [pmc_page(range(20), 22, 'second'), pmc_page([19, 20], 22)]
        result = self.run_channels(self.channels['epmc-drug'])
        self.assertEqual((result['added'], result['duplicates']), (21, 1))
        fetch.side_effect = [pmc_page([0], 1)]
        repeated = self.run_channels(self.channels['epmc-science'])
        self.assertEqual(repeated['deduped'], 1)
        with self.library.connect() as db:
            row = db.execute("SELECT id FROM news WHERE url='https://doi.org/10.1234/test-0'").fetchone()
            item = self.library.news_detail(db, row['id'])
            self.assertEqual(len(item['channel_names']), 2)
            self.assertIn('drug discovery', item['matched_words'])
            self.assertNotIn('_metadata', item)
            self.assertNotIn('raw', item)

    @patch('collect.download')
    def test_stop_on_repeated_cursor_and_cap(self, fetch):
        fetch.side_effect = [pmc_page(range(20), 100, 'repeat'), pmc_page(range(20, 40), 100, 'repeat')]
        stats, items = collect.poll_channel(self.channels['epmc-drug'], DAY, DAY)
        self.assertEqual((len(items), stats['limited'], stats['pages']), (40, True, 2))
        fetch.side_effect = [pmc_page(range(i*20, i*20+20), 101, f'page-{i}') for i in range(5)]
        result = self.run_channels(self.channels['epmc-drug'])
        self.assertEqual((result['added'], result['limited']), (100, 1))
        self.assertIn('5 页', result['channels'][0]['note'])

    @patch('collect.download')
    def test_failed_page_saved_then_retry_only_failed(self, fetch):
        fetch.side_effect = [pmc_page(range(20), 21, 'second'), TimeoutError('offline')]
        wf = Workflow(self.library)
        run, _ = wf.claim('手动')
        with patch('watch.plan', return_value=[self.channels['epmc-drug'], self.channels['openai']]), \
                patch('collect.read_feed', return_value={'items': []}):
            first = wf.execute(run, days=3)
        self.assertEqual((first['added'], first['limited'], first['empty'], first['errors']), (20, 1, 1, 1))
        self.assertEqual(first['channels'][0]['status'], '部分失败')
        retry = {}
        run, _ = wf.claim('重试', retry)
        fetch.side_effect = [pmc_page(range(20), 21, 'second'), pmc_page([20], 21)]
        with patch('collect.read_feed', side_effect=AssertionError('Successful channel must be skipped')):
            result = wf.execute(run, days=1, retry=retry)
        self.assertEqual(result['retry_of'], first['id'])
        self.assertEqual(result['start'], first['start'])
        self.assertEqual((result['added'], result['duplicates'], result['errors']), (1, 20, 0))
        self.assertEqual([c['id'] for c in result['channels']], ['epmc-drug'])
        with self.assertRaises(ValueError):
            wf.start(retry_failed=True)

    @patch('collect.read_feed')
    def test_failure_empty_filtered_and_cap(self, feed):
        channel = self.channels['openai']
        feed.side_effect = OSError('offline')
        failure = self.run_channels(channel)
        self.assertEqual((failure['errors'], failure['empty']), (1, 0))
        feed.side_effect = None
        feed.return_value = {'items': [{'title': f'Story {i}', 'event_day': DAY, 'summary': '',
                                        'url': f'https://example.org/{i}'} for i in range(31)]}
        filtered = self.run_channels({**channel, 'match': True})
        self.assertEqual((filtered['filtered'], filtered['empty']), (1, 0))
        self.assertEqual(filtered['channels'][0]['filtered'], 31)
        capped = self.run_channels(channel)
        self.assertEqual((capped['limited'], capped['added']), (1, 30))

    @patch('collect.download')
    def test_arxiv_versions_and_publication_in_one_event(self, fetch):
        fetch.side_effect = [arxiv_page([1], 1, 1), arxiv_page([1], 1, 2, '10.1234/TEST-2'), pmc_page([2], 1)]
        first = self.run_channels(self.channels['arxiv-science'])
        second = self.run_channels(self.channels['arxiv-science'])
        self.assertEqual((first['added'], second['duplicates']), (1, 1))
        self.run_channels(self.channels['epmc-drug'])
        with self.library.connect() as db:
            db.execute("UPDATE news SET event_day='2020-01-01' WHERE tier='论文预印本'")
            refresh_groups(db)
            self.assertEqual(self.library.find_news(db, grouped=True)['total'], 1)
            preprint = self.library.find_news(db, tier='论文预印本')['items'][0]
            item = self.library.news_detail(db, preprint['id'])
            self.assertEqual(item['version_history'], ['预印本 v1', '预印本 v2', '期刊发表'])
            self.assertEqual(len({s['url'] for s in item['event_sources']}), 2)
            self.assertTrue(any(link['url'].endswith('v1') for link in item['links']))
            self.assertTrue(any(link['url'].endswith('v2') for link in item['links']))
            published_id = self.library.find_news(db, tier='一手发布')['items'][0]['id']
            self.assertEqual(self.library.news_detail(db, published_id)['version_history'], item['version_history'])
            self.assertIn('10.1234/test-2', report_markdown(make_report(self.library, db, DAY)))

    def test_migrate_trial_without_changing_annotations_or_regulatory_news(self):
        with self.library.connect() as db:
            upsert_news(db, prepare_news(id='trial', title='trial', source='ClinicalTrials.gov', tier='监管原文',
                                         url='https://clinicaltrials.gov/study/NCT00000001'))
            upsert_news(db, prepare_news(id='fda', title='FDA', source='FDA', tier='监管原文',
                                         url='https://www.fda.gov/example'))
            db.execute("INSERT INTO annotations VALUES ('trial', 1,'keep',0,NULL)")
            self.library.set_setting(db, 'event_index', '2-legacy')
        upgraded = Library(self.library.path)
        with upgraded.connect() as db:
            trial = upgraded.news_detail(db, 'trial')
            self.assertEqual((trial['tier'], trial['identifier'], trial['note']), ('试验登记', 'NCT00000001', 'keep'))
            self.assertEqual(upgraded.find_news(db, channel='primary')['total'], 2)
            self.assertEqual(upgraded.find_news(db, tier='监管原文')['items'][0]['id'], 'fda')


if __name__ == '__main__':
    unittest.main()
