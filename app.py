import argparse
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import sys
import threading
import traceback
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree.ElementTree import ParseError

from collect import save_manual
from editorial import display_news
from feed_reader import read_feed
from importer import load_workbook_snapshot
from site_reader import SITE_SOURCES, read_site
from store import Library, ROOT, iso_day, stamp, today
import watch
from workflow import Workflow, ask, make_report, report_markdown, run_cutoff, schedule_config


DEFAULT_BOOK = ROOT / 'data' / 'history.xlsx'
DEFAULT_DB = ROOT / 'data' / 'news.sqlite3'
DEMO_DB = ROOT / 'data' / 'demo.sqlite3'
ASSETS = {'/': ('index.html', 'text/html'), '/index.html': ('index.html', 'text/html'),
          '/app.js': ('app.js', 'text/javascript'), '/relation-graph.js': ('relation-graph.js', 'text/javascript'),
          '/subscriptions.js': ('subscriptions.js', 'text/javascript'),
          '/templates.css': ('templates.css', 'text/css'),
          '/sample.html': ('sample.html', 'text/html'),
          '/status.js': ('status.js', 'text/javascript'),
          '/watch.js': ('watch.js', 'text/javascript'),
          '/styles.css': ('styles.css', 'text/css')}


class NotFound(Exception):
    pass


def bounded_int(value, low, high):
    return min(high, max(low, int(value)))


def require_item(library, db, identifier):
    item = library.news_detail(db, identifier)
    if not item:
        raise NotFound('资讯不存在。')
    return item


def save_annotation(db, identifier, data):
    current = db.execute('SELECT * FROM annotations WHERE news_id=?', (identifier,)).fetchone()
    current = dict(current) if current else {'favorite': 0, 'note': '', 'research': 0, 'follow_up': None}
    for field in ('favorite', 'research'):
        if field in data:
            if not isinstance(data[field], bool):
                raise ValueError('标注状态应为布尔值。')
            current[field] = int(data[field])
    if 'note' in data:
        current['note'] = str(data['note'] or '').strip()[:4000]
    if 'follow_up' in data:
        current['follow_up'] = iso_day(data['follow_up'])
    db.execute('''INSERT INTO annotations VALUES (?,?,?,?,?) ON CONFLICT(news_id) DO UPDATE SET
                  favorite=excluded.favorite,note=excluded.note,research=excluded.research,follow_up=excluded.follow_up''',
               (identifier, current['favorite'], current['note'], current['research'], current['follow_up']))


def save_draft(db, item, data):
    state = data.get('state') or '草稿'
    if state not in ('草稿', '已审核', '已发布', '未处理'):
        raise ValueError('未知的草稿状态。')
    body = data.get('body')
    if body is None:
        day = item['event_day'] or '日期待补'
        summary = item['summary'] if item['summary'] != item['title'] else ''
        if summary and item['verification'] != '已核实一手':
            summary = f'据现有资料，{summary}'
        impact = f'\n\n值得关注\n{item["impact"][:320]}' if item['impact'] else ''
        link_label = '新闻索引' if item['evidence'] == 'Google 新闻索引' else '原文链接'
        link = f'\n{link_label} {item["url"]}' if item['url'] else '\n原文链接待补。'
        body = (item['headline'] + (f'\n\n{summary[:600]}' if summary else '') + impact +
                f'\n\n{day} · {item["source_label"]} · {item["verification"]}{link}')
    body = str(body).strip()[:8000]
    if state != '未处理' and not body:
        raise ValueError('草稿内容不能为空。')
    db.execute('''INSERT INTO drafts VALUES (?,?,?,?) ON CONFLICT(news_id) DO UPDATE SET
                  body=excluded.body,state=excluded.state,updated_at=excluded.updated_at''',
               (item['id'], body, state, stamp()))


def recent_runs(db, limit):
    records = [dict(row) for row in db.execute('SELECT * FROM runs ORDER BY id DESC LIMIT ?', (limit,))]
    cutoff = run_cutoff()
    for item in records:
        if item['status'] == '运行中' and item['started_at'] < cutoff:
            item['status'] = '中断'
        item['result'] = json.loads(item['result']) if item['result'] else None
    return records


class NewsServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not hasattr(socket, 'SO_EXCLUSIVEADDRUSE')

    def __init__(self, port, library, demo=False):
        self.demo = demo
        self.library = library
        self.workflow = Workflow(library)
        super().__init__(('127.0.0.1', port), Handler)

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        if getattr(self, 'command', '') in ('POST', 'PUT') and getattr(self, 'path', '') not in ('/api/ask',):
            super().log_message(format, *args)

    def write(self, status, media, payload, *, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', media + '; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(payload)

    def write_json(self, data, status=200):
        self.write(status, 'application/json', json.dumps(data, ensure_ascii=False).encode('utf-8'))

    def json_body(self):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('请求必须使用 JSON。')
        length = int(self.headers.get('Content-Length', '0'))
        if length <= 0 or length > 400_000:
            raise ValueError('请求体为空或过长。')
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError('JSON 请求需为对象。')
        return data

    def dispatch(self, write=False):
        port = self.server.server_port
        hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if self.headers.get('Host', '') not in hosts:
            self.write_json({'error': '看板仅绑定本机地址。'}, 403)
            return
        origin = self.headers.get('Origin')
        if write and origin and origin not in {f'http://{host}' for host in hosts}:
            self.write_json({'error': '请求需要来自本地看板。'}, 403)
            return
        parts = urlsplit(self.path)
        route = unquote(parts.path)
        params = {key: values[-1] for key, values in parse_qs(parts.query).items()}
        try:
            if write:
                self.write_json(self.change(route, self.json_body()))
            elif route in ASSETS:
                file, media = ASSETS[route]
                self.write(200, media, (ROOT / 'static' / file).read_bytes())
            else:
                data = self.read(route, params)
                if route.endswith('.md'):
                    self.write(200, 'text/markdown', report_markdown(data).encode('utf-8'),
                               filename=f'ai-news-{data["day"]}.md')
                else:
                    self.write_json(data)
        except NotFound as err:
            self.write_json({'error': str(err)}, 404)
        except watch.ProfileConflict as err:
            self.write_json({'error': str(err)}, 409)
        except (ValueError, TypeError) as err:
            self.write_json({'error': str(err)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            self.write_json({'error': '服务处理失败，请查看启动终端。'}, 500)

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(write=True)

    def do_PUT(self):
        self.dispatch(write=True)

    def read(self, route, query):
        library = self.server.library
        with library.connect() as db:
            if route == '/api/overview':
                config = watch.profile(library, db)
                first = watch.needs_setup(library, db, config)
                return {**library.overview(db), 'demo': self.server.demo, 'first': first,
                        'runs': recent_runs(db, 1), 'active': [] if first else [c['id'] for c in watch.plan(config)],
                        'watched_topics': [] if first else [t['name'] for t in config['topics'] if t['enabled']]}
            if route == '/api/status':
                return {'demo': self.server.demo, 'runs': recent_runs(db, 1)}
            if route == '/api/news':
                keys = ('q', 'topic', 'tier', 'channel', 'verification', 'origin', 'start', 'end', 'basis', 'term', 'order', 'lang')
                return library.find_news(db, **{k: query[k] for k in keys if k in query},
                                         saved=query.get('saved') == '1', queue=query.get('queue') == '1',
                                         grouped=query.get('grouped') == '1',
                                         limit=bounded_int(query.get('limit', 24), 1, 60),
                                         offset=bounded_int(query.get('offset', 0), 0, 1_000_000))
            if route.startswith('/api/news/'):
                return require_item(library, db, route.rsplit('/', 1)[-1])
            if route == '/api/terms':
                result = library.terms(db, query.get('q', '')[:300], query.get('layer', ''),
                                       bounded_int(query.get('limit', 50), 1, 100),
                                       bounded_int(query.get('offset', 0), 0, 1_000_000))
                return {**result, 'status':library.graph_status(db)}
            if route.startswith('/api/terms/'):
                detail = library.term_detail(db, route.rsplit('/', 1)[-1])
                if not detail:
                    raise NotFound('术语不存在。')
                return detail
            if route == '/api/reports':
                return {'items': [dict(row) for row in db.execute(
                    'SELECT day,generated_at FROM reports ORDER BY day DESC LIMIT 60')]}
            if route.startswith('/api/reports/'):
                date = iso_day(route.rsplit('/', 1)[-1].removesuffix('.md'))
                row = db.execute('SELECT content FROM reports WHERE day=?', (date,)).fetchone()
                if not row:
                    raise NotFound('该日期还没有日报。')
                report = json.loads(row['content'])
                if 'view' in query and not route.endswith('.md'):
                    options = {k: query[k] for k in ('lang','topic','order') if k in query}
                    report['topic_options'] = [r[0] for r in db.execute('''SELECT DISTINCT topic FROM news
                        WHERE (event_day=? OR added_day=?) AND topic<>'' ORDER BY topic''', (date,date))]
                    report['lists'] = {
                        'events': library.find_news(db, start=date, end=date, limit=24,
                                                    offset=bounded_int(query.get('events', 0), 0, 1_000_000), **options),
                        'backfill': library.find_news(db, start=date, end=date, basis='added', exclude_day=date, limit=24,
                                                      offset=bounded_int(query.get('backfill', 0), 0, 1_000_000), **options),
                    }
                for field in ('events', 'backfill'):
                    report[field] = [display_news(item) for item in report[field]]
                return report
            if route == '/api/sources':
                config = watch.profile(library, db)
                if watch.needs_setup(library, db, config):
                    for channel in config['channels']:
                        channel['enabled'] = False
                runs = recent_runs(db, 10)
                references, history_review = watch.historical_directory(db)
                return {'sources': references, 'history_review': history_review,
                        'bundles': watch.bundle_index(library, db, config), 'demo': self.server.demo,
                        'profile': config, 'active': [c['id'] for c in watch.plan(config)], 'runs': runs,
                        'templates': [*watch.DEFAULT_CHANNELS, *watch.DEFAULTS['subscriptions'], *watch.DEFAULTS['bookmarks']],
                        'types': watch.API_SOURCES, 'sites': SITE_SOURCES, 'tiers': watch.TIERS,
                        'schedule': schedule_config(library, db)}
            if route == '/api/watch-profile':
                return watch.profile(library, db)
            if route == '/api/media-scan':
                return watch.media_scan(db, watch.profile(library, db))
        raise NotFound('页面不存在。')

    def change(self, route, data):
        library = self.server.library
        if route == '/api/collect':
            with library.connect() as db:
                config = watch.profile(library, db)
                if watch.needs_setup(library, db, config):
                    raise ValueError('请先应用模板或保存个人订阅。')
                if not any(watch.plan(config)):
                    raise ValueError('请先启用至少一个可采集信源。')
            retry = data.get('retry_failed', False)
            if not isinstance(retry, bool):
                raise ValueError('重试选项应为布尔值。')
            return self.server.workflow.start(days=bounded_int(data.get('days', 7), 1, 30), retry_failed=retry)
        if route == '/api/feed-check':
            site = data.get('site')
            try:
                feed = read_site(site) if site else read_feed(data.get('url'))
            except ParseError as err:
                message = '无法解析新闻索引。' if site else '无法解析订阅，请检查是否为 RSS 或 Atom 地址。'
                raise ValueError(message) from err
            except OSError as err:
                raise ValueError(f'无法读取信源：{str(err)[:180]}') from err
            return {**feed, 'count': len(feed['items']), 'items': feed['items'][:3]}
        if route == '/api/manual':
            return save_manual(library, data)
        with library.connect() as db:
            if route == '/api/bundle':
                db.execute('BEGIN IMMEDIATE')
                return watch.change_bundle(library, db, data)
            if route == '/api/graph/refresh':
                db.execute('BEGIN IMMEDIATE')
                return library.rebuild_graph(db)
            if route == '/api/terms' or route.startswith('/api/terms/'):
                db.execute('BEGIN IMMEDIATE')
                identifier = route[len('/api/terms/'):]
                return library.save_term(db, identifier, data)
            if route.startswith('/api/news-terms/'):
                db.execute('BEGIN IMMEDIATE')
                news = route.rsplit('/', 1)[-1]
                term, linked = data.get('term'), data.get('linked')
                if not isinstance(term, str) or not isinstance(linked, bool):
                    raise ValueError('请选择要修改的术语关联。')
                if not db.execute('SELECT 1 FROM news WHERE id=?', (news,)).fetchone():
                    raise NotFound('资讯不存在。')
                if not db.execute('SELECT 1 FROM terms WHERE id=?', (term,)).fetchone():
                    raise NotFound('术语不存在。')
                db.execute('''INSERT INTO news_term_overrides VALUES (?,?,?)
                    ON CONFLICT(news_id,term_id) DO UPDATE SET linked=excluded.linked''', (news,term,linked))
                return require_item(library, db, news)
            if route == '/api/watch-profile':
                db.execute('BEGIN IMMEDIATE')
                return watch.save_profile(library, db, data)
            if route == '/api/ask':
                return ask(library, db, data.get('question'), data.get('context'))
            if route == '/api/reports':
                return make_report(library, db, data.get('day') or today())
            if route == '/api/schedule':
                at, enabled = data.get('time'), data.get('enabled')
                if not isinstance(enabled, bool) or not isinstance(at, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', at):
                    raise ValueError('请选择有效的北京时间。')
                if enabled and watch.needs_setup(library, db, watch.profile(library, db)):
                    raise ValueError('开启定时采集前，请先应用模板或保存个人订阅。')
                config = {'enabled': enabled, 'time': at}
                library.set_setting(db, 'schedule', config)
                return config
            for prefix, action in (('/api/annotation/', save_annotation), ('/api/draft/', save_draft)):
                if route.startswith(prefix):
                    identifier = route[len(prefix):]
                    db.execute('BEGIN IMMEDIATE')
                    item = require_item(library, db, identifier)
                    action(db, identifier if action is save_annotation else item, data)
                    return require_item(library, db, identifier)
        raise NotFound('操作不存在。')


def seed_demo(library):
    with library.connect() as db:
        if library.setting(db, 'demo_loaded'):
            return
    samples = json.loads((ROOT / 'demo_news.json').read_text(encoding='utf-8'))
    for sample in samples:
        save_manual(library, sample)
    with library.connect() as db:
        library.set_setting(db, 'demo_loaded', True)


def main():
    cli = argparse.ArgumentParser(description='本地 AI 资讯看板')
    cli.add_argument('--db', type=Path)
    cli.add_argument('--demo', action='store_true', help='加载公开示例。默认使用 data/demo.sqlite3。')
    cli.add_argument('--workbook', type=Path, default=DEFAULT_BOOK)
    cli.add_argument('--port', type=int, default=8765)
    cli.add_argument('--no-scheduler', action='store_true')
    cli.add_argument('--skip-import', action='store_true')
    cli.add_argument('--open-browser', action='store_true')
    cli.add_argument('--day', default=None)
    cli.add_argument('--days', type=int, choices=range(1, 31), default=7, metavar='1-30')
    cli.add_argument('operation', nargs='?', default='serve', choices=('serve', 'import', 'report', 'collect'))
    args = cli.parse_args()
    if args.demo and args.operation == 'import':
        cli.error('导入工作簿时请省略 --demo。')
    default_db = DEMO_DB if args.demo else DEFAULT_DB
    library = Library(args.db or default_db)
    if not args.demo and args.workbook.is_file() and (not args.skip_import or args.operation == 'import'):
        result = load_workbook_snapshot(library, args.workbook, force=args.operation == 'import')
        print(json.dumps({'导入': result}, ensure_ascii=False), flush=True)
    elif args.operation == 'import':
        cli.error(f'找不到工作簿 {args.workbook}')
    library.setup_graph()
    if args.demo:
        seed_demo(library)

    if args.operation == 'import':
        return 0
    if args.operation == 'report':
        with library.connect() as db:
            report = make_report(library, db, args.day or today())
        print(report_markdown(report))
        return 0
    if args.operation == 'collect':
        workflow = Workflow(library)
        run_id, claimed = workflow.claim('手动')
        if not claimed:
            print(f'已有采集在运行，编号 {run_id}。')
            return 0
        result = workflow.execute(run_id, args.days)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result['status'] == '失败')

    with library.connect() as db:
        if not db.execute('SELECT 1 FROM reports WHERE day=?', (today(),)).fetchone():
            make_report(library, db, today())
    try:
        server = NewsServer(args.port, library, demo=args.demo)
    except OSError as err:
        if err.errno != errno.EADDRINUSE and getattr(err, 'winerror', None) != 10048:
            raise
        print(f'端口 {args.port} 已被占用。如果看板已启动，请打开 http://127.0.0.1:{args.port}。',
              file=sys.stderr)
        next_port = 8767 if args.port == 8766 else 8766
        print(f'若端口被占用，在原启动命令后加 --port {next_port}',
              file=sys.stderr)
        return 1
    stop = threading.Event()
    with server:
        if not args.no_scheduler:
            threading.Thread(target=server.workflow.run_schedule, args=(stop,), daemon=True).start()
        with library.connect() as db:
            first = watch.needs_setup(library, db, watch.profile(library, db))
        page = 'sources' if first and not args.demo else 'overview'
        print(f'AI 资讯看板已启动 http://127.0.0.1:{server.server_port}/#{page}', flush=True)
        if args.open_browser:
            import webbrowser
            threading.Thread(target=webbrowser.open, args=(f'http://127.0.0.1:{server.server_port}/#{page}',), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
    return 0


if __name__ == '__main__':
    sys.exit(main())
