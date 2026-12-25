"""End-to-end local HTTP tests with a temporary database and no network feeds."""
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app import NewsServer
import collect
from store import Library, today


class ObserverHTTPTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Library(Path(folder.name) / 'observer.sqlite3')
        self.library.setup_graph()
        for name in ('download', 'read_feed', 'read_site'):
            mock = patch.object(collect, name, side_effect=AssertionError('Unexpected network request'))
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)
        log = patch('app.Handler.log_message')
        log.start()
        self.addCleanup(log.stop)
        self.server = NewsServer(0, self.library)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def request(self, path, payload=None, expected=200):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            if payload is None:
                conn.request('GET', path)
            else:
                conn.request('POST', path, json.dumps(payload).encode(), {'Content-Type': 'application/json'})
            response = conn.getresponse()
            text = response.read().decode('utf-8')
            self.assertEqual(response.status, expected, (path, text[:300]))
            if response.headers.get_content_type() == 'application/json':
                return json.loads(text)
            return response.headers, text
        finally:
            conn.close()

    def bundle(self, key, revision, action='apply', mode='replace', expected=200):
        return self.request('/api/bundle', {'id': key, 'purpose': 'brief', 'revision': revision,
                                            'mode': mode, 'action': action}, expected)

    def wait_for_run(self, run_id):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            current = self.request('/api/status')['runs'][0]
            self.assertEqual(current['id'], run_id)
            if current['status'] != '运行中':
                self.assertIsNotNone(current['completed_at'])
                self.assertNotIn('report_error', current['result'])
                return current
            time.sleep(0.02)
        self.fail(f'Timed out waiting for run {run_id}')

    def test_first_run_preview_merge_undo_and_local_annotations(self):
        status = self.request('/api/status')
        self.assertFalse(status['demo'])
        self.assertEqual(status['runs'], [])
        start = self.request('/api/sources')
        self.assertTrue(start['bundles']['first'])
        self.assertEqual(len(start['bundles']['items']), 8)
        self.assertEqual(start['active'], [])
        self.request('/api/collect', {}, 400)
        self.request('/api/schedule', {'enabled': True, 'time': '09:10'}, 400)
        self.assertIn('历史样例', self.request('/sample.html')[1])
        self.assertEqual(self.request('/api/overview')['total'], 0)

        before = self.bundle('07', 0, 'preview')
        self.assertEqual((before['before'], before['after']), (0, 2))
        self.assertEqual(self.request('/api/sources')['profile'], start['profile'])
        applied = self.bundle('07', 0)
        self.assertEqual(self.request('/api/sources')['profile'], applied)
        self.assertCountEqual(self.request('/api/overview')['active'], ['epmc-trial', 'trials-trial'])
        self.bundle('07', 0, expected=409)
        self.bundle('07', applied['revision'], 'undo')
        self.assertTrue(self.request('/api/overview')['first'])
        self.request('/api/collect', {}, 400)

        rev = self.request('/api/sources')['profile']['revision']
        saved = self.bundle('07', rev)
        news_id = self.request('/api/manual', {'url': 'https://example.org/fixture', 'topic': '研究',
                                               'title': '一条本地记录', 'event_day': today()})['id']
        self.request('/api/annotation/' + news_id, {'favorite': True, 'note': '保留我的笔记'})
        preview = self.bundle('08', saved['revision'], 'preview', 'merge')
        self.assertEqual((preview['before'], preview['after'], preview['paused']), (2, 4, []))
        merged = self.bundle('08', saved['revision'], mode='merge')
        self.assertEqual(len(self.request('/api/sources')['active']), 4)
        restored = self.bundle('08', merged['revision'], 'undo')
        self.assertEqual(restored, dict(saved, revision=merged['revision'] + 1))
        self.bundle('08', restored['revision'], 'undo', expected=409)
        item = self.request('/api/news/' + news_id)
        self.assertEqual((item['note'], item['favorite']), ('保留我的笔记', 1))
        self.download.assert_not_called()
        self.read_feed.assert_not_called()
        self.read_site.assert_not_called()

    def test_collect_running_status_retry_only_failed_and_report_export(self):
        saved = self.bundle('07', 0)
        self.request('/api/collect', {'retry_failed': 'false'}, 400)
        self.request('/api/collect', {'retry_failed': True}, 400)
        day = today()
        gate = threading.Event()

        def respond(endpoint, params):
            if endpoint == collect.TRIALS_API:
                raise TimeoutError('fixture timeout')
            self.assertEqual(endpoint, collect.EUROPE_PMC)
            self.assertTrue(gate.wait(5))
            return json.dumps({'hitCount': 1, 'resultList': {'result': [
                {'id': '123', 'source': 'MED', 'doi': '10.1234/sample', 'firstPublicationDate': day,
                 'title': 'AI for clinical validation', 'journalInfo': {'journal': {'title': 'Example'}}}
            ]}}).encode()

        self.download.side_effect = respond
        first = self.request('/api/collect', {'days': 7})
        try:
            self.assertTrue(first['started'])
            self.assertEqual(self.request('/api/status')['runs'][0]['status'], '运行中')
            self.assertEqual(self.request('/api/collect', {}), {'id': first['id'], 'started': False})
        finally:
            gate.set()
        run = self.wait_for_run(first['id'])
        result = run['result']
        self.assertEqual(run['status'], '部分完成', result)
        self.assertEqual((result['success'], result['errors'], result['added']), (1, 1, 1))
        self.assertEqual([c['id'] for c in result['channels'] if c['error']], ['trials-trial'])
        self.assertEqual(self.request('/api/overview')['runs'][0], run)
        self.assertEqual(self.request('/api/sources')['runs'][0], run)
        article = self.request('/api/news')['items'][0]
        self.assertIn('clinical validation', article['matched_words'])
        self.assertEqual(article['version'], '期刊发表')
        self.request('/api/annotation/' + article['id'], {'note': '核对全文'})

        self.download.reset_mock()
        self.download.side_effect = None
        self.download.return_value = json.dumps({'totalCount': 1, 'studies': [{'protocolSection': {
            'identificationModule': {'nctId': 'NCT00000001', 'briefTitle': 'Clinical validation of AI'},
            'statusModule': {'lastUpdatePostDateStruct': {'date': day}}}}]}).encode()
        retry = self.request('/api/collect', {'retry_failed': True, 'days': 1})
        second = self.wait_for_run(retry['id'])
        after = second['result']
        self.assertEqual((second['status'], second['kind'], after['retry_of']), ('完成', '重试', first['id']))
        self.assertEqual((after['start'], after['end']), (result['start'], result['end']))
        self.assertEqual(after['added'], 1)
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(self.download.call_args.args[0], collect.TRIALS_API)
        self.request('/api/collect', {'retry_failed': True}, 400)
        self.assertEqual(self.request('/api/sources')['runs'], [second, run])
        self.assertEqual(self.request('/api/status')['runs'], [second])
        self.assertEqual(self.request('/api/news/' + article['id'])['note'], '核对全文')
        self.assertEqual(self.request('/api/reports/' + day + '?view=1')['lists']['events']['total'], 2)
        self.bundle('02', saved['revision'])
        self.assertEqual(self.request('/api/overview')['total'], 2)
        self.assertEqual(self.request('/api/reports', {'day': day})['event_count'], 2)
        headers, markdown = self.request('/api/reports/' + day + '.md')
        self.assertEqual(headers.get_content_type(), 'text/markdown')
        self.assertIn(f'ai-news-{day}.md', headers['Content-Disposition'])
        self.assertIn('https://doi.org/10.1234/sample', markdown)
        self.assertIn('https://clinicaltrials.gov/study/NCT00000001', markdown)
        self.assertIn('试验登记', markdown)
        self.assertNotIn('监管原文', markdown)
        self.assertNotIn('核对全文', markdown)

    def test_feeds_distinguish_empty_filtered_and_duplicates(self):
        profile = self.bundle('02', 0)
        profile['filters'] = {'include': ['Agent'], 'exclude': ['招聘']}
        self.request('/api/watch-profile', profile)

        def response(url):
            titles = {'openai': ['Agent update'], 'deepmind': [], 'qwen': ['Agent 招聘']}
            key = next(k for k in titles if k in url)
            return {'items': [{'title': title, 'event_day': today(), 'summary': '',
                               'url': f'https://example.org/{key}'} for title in titles[key]]}

        self.read_feed.side_effect = response
        for added in (1, 0):
            run = self.wait_for_run(self.request('/api/collect', {})['id'])
            result = run['result']
            self.assertEqual((result['success'], result['errors'], result['empty'], result['filtered']), (3, 0, 1, 1))
            self.assertEqual((result['added'], result['deduped']), (added, 1 - added))
            self.assertEqual(self.request('/api/news')['total'], 1)


if __name__ == '__main__':
    unittest.main()
