from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from editorial import INDEX_REVISION, SOURCE_GROUPS, display_news, headline_language, searchable_text
from events import GROUP_REVISION, refresh_groups
from graph_data import neighborhood
import graph_catalog


ROOT = Path(__file__).resolve().parent
CHINA = timezone(timedelta(hours=8), 'Asia/Shanghai')


SCHEMA = '''
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, event TEXT NOT NULL,
    event_day TEXT, added_day TEXT, fetched_at TEXT,
    source TEXT NOT NULL, tier TEXT NOT NULL, topic TEXT NOT NULL,
    verification TEXT NOT NULL, url TEXT, url_key TEXT, fingerprint TEXT,
    evidence TEXT NOT NULL, summary TEXT NOT NULL, impact TEXT NOT NULL,
    insight TEXT NOT NULL, publish_status TEXT NOT NULL, draft TEXT NOT NULL,
    social TEXT NOT NULL, origin TEXT NOT NULL, raw TEXT NOT NULL,
    search_text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS news_event ON news(event_day DESC, added_day DESC);
CREATE INDEX IF NOT EXISTS news_added ON news(added_day DESC);
CREATE INDEX IF NOT EXISTS news_url ON news(url_key);
CREATE INDEX IF NOT EXISTS news_fingerprint ON news(fingerprint);
CREATE TABLE IF NOT EXISTS event_members (
    news_id TEXT PRIMARY KEY REFERENCES news ON DELETE CASCADE,
    event_id TEXT NOT NULL, member_count INTEGER NOT NULL, priority INTEGER NOT NULL,
    primary_link INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS events_by_group ON event_members(event_id);
CREATE TABLE IF NOT EXISTS terms (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, alias TEXT NOT NULL,
    layer TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL,
    scenario TEXT NOT NULL, raw TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS term_edges (
    domain_id TEXT REFERENCES terms ON DELETE CASCADE,
    skill_id TEXT REFERENCES terms ON DELETE CASCADE,
    PRIMARY KEY (domain_id, skill_id)
);
CREATE INDEX IF NOT EXISTS neighbors_by_skill ON term_edges(skill_id);
CREATE TABLE IF NOT EXISTS news_terms (
    news_id TEXT REFERENCES news ON DELETE CASCADE,
    term_id TEXT REFERENCES terms ON DELETE CASCADE,
    PRIMARY KEY (news_id, term_id)
);
CREATE INDEX IF NOT EXISTS news_by_term ON news_terms(term_id);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT, source_type TEXT NOT NULL,
    tier TEXT NOT NULL, coverage TEXT NOT NULL, state TEXT NOT NULL, notes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS annotations (
    news_id TEXT PRIMARY KEY REFERENCES news ON DELETE CASCADE,
    favorite INTEGER NOT NULL, note TEXT NOT NULL, research INTEGER NOT NULL,
    follow_up TEXT
);
CREATE TABLE IF NOT EXISTS drafts (
    news_id TEXT PRIMARY KEY REFERENCES news ON DELETE CASCADE,
    body TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_links (
    news_id TEXT REFERENCES news ON DELETE CASCADE,
    url TEXT NOT NULL, label TEXT NOT NULL, PRIMARY KEY(news_id, url)
);
CREATE TABLE IF NOT EXISTS reports (
    day TEXT PRIMARY KEY, generated_at TEXT NOT NULL, content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS weekly_import (
    id TEXT PRIMARY KEY, raw TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
    started_at TEXT NOT NULL, completed_at TEXT, result TEXT
);
CREATE INDEX IF NOT EXISTS run_date ON runs(kind, started_at);
'''

FTS_SCHEMA = '''
CREATE VIRTUAL TABLE IF NOT EXISTS news_fts USING fts5(
    search_text, content='news', content_rowid='rowid', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS news_fts_insert AFTER INSERT ON news BEGIN
    INSERT INTO news_fts(rowid, search_text) VALUES (new.rowid, new.search_text);
END;
CREATE TRIGGER IF NOT EXISTS news_fts_delete AFTER DELETE ON news BEGIN
    INSERT INTO news_fts(news_fts, rowid, search_text) VALUES ('delete', old.rowid, old.search_text);
END;
CREATE TRIGGER IF NOT EXISTS news_fts_update AFTER UPDATE OF search_text ON news BEGIN
    INSERT INTO news_fts(news_fts, rowid, search_text) VALUES ('delete', old.rowid, old.search_text);
    INSERT INTO news_fts(rowid, search_text) VALUES (new.rowid, new.search_text);
END;
'''

NEWS_COLUMNS = '''id title event event_day added_day fetched_at source tier topic verification
                 url url_key fingerprint evidence summary impact insight publish_status draft social origin
                 raw search_text'''.split()
UPDATES = ', '.join(f'{field}=excluded.{field}' for field in NEWS_COLUMNS[1:])
NEWS_WRITE = (f'INSERT INTO news ({", ".join(NEWS_COLUMNS)}) VALUES '
              f'({", ".join("?" for _ in NEWS_COLUMNS)}) ON CONFLICT(id) DO UPDATE SET {UPDATES}')

ANNOTATION_JOIN = '''LEFT JOIN annotations a ON a.news_id=n.id
                     LEFT JOIN drafts d ON d.news_id=n.id'''
NEWS_JOIN = ANNOTATION_JOIN + ' LEFT JOIN event_members em ON em.news_id=n.id'
NEWS_SELECT = '''n.id,n.title,n.event,n.event_day,n.added_day,n.source,n.tier,n.topic,
                 n.verification,n.url,n.evidence,n.summary,n.origin,n.raw AS _metadata,
                 COALESCE(a.favorite,0) favorite,COALESCE(a.research,0) research,a.follow_up,
                 COALESCE(d.state,n.publish_status) publish_status,
                 em.event_id,COALESCE(em.member_count,1) event_members,COALESCE(em.primary_link,0) primary_link'''
NEWS_LANGUAGE = 'headline_language(n.id,n.title,n.event,n.summary)'


def now():
    return datetime.now(CHINA)


def today():
    return now().date().isoformat()


def stamp():
    return now().isoformat(timespec='seconds')


def iso_day(value):
    return date.fromisoformat(value).isoformat() if value else None


def stable_id(prefix, *parts):
    digest = hashlib.sha256('\x1f'.join(str(part) for part in parts).encode()).hexdigest()[:24]
    return f'{prefix}-{digest}'


def json_text(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def safe_url(value):
    raw = str(value or '').strip()
    if len(raw) > 4096 or not raw or any(c.isspace() or ord(c) < 32 for c in raw):
        return None
    try:
        url = urlsplit(raw)
        if url.scheme.lower() in ('https', 'http') and url.hostname and not url.username and not url.password:
            return raw
    except ValueError:
        return None
    return None


def canonical_url(value):
    valid = safe_url(value)
    if not valid:
        return None
    url = urlsplit(valid)
    query = [(k, v) for k, v in parse_qsl(url.query) if not k.lower().startswith('utm_')
             and k.lower() not in {'fbclid', 'gclid', 'mc_cid', 'mc_eid'}]
    return urlunsplit(('https', url.netloc.lower().removeprefix('www.'),
                       url.path.rstrip('/') or '/', urlencode(sorted(query)), ''))


def event_fingerprint(title, topic, event_day):
    cleaned = re.sub(r'[^\w]+', '', title.casefold())
    return stable_id('event', cleaned, topic, event_day or '')


def prepare_news(**fields):
    defaults = dict(event='', event_day=None, added_day=today(), fetched_at=stamp(),
                    source='', tier='媒体转述', topic='', verification='待核实',
                    url=None, fingerprint=None, evidence='元数据', summary='', impact='', insight='',
                    publish_status='未处理', draft='', social='', origin='本地', raw={})
    defaults.update(fields)
    defaults['url'] = safe_url(defaults['url'])
    defaults['url_key'] = canonical_url(defaults['url'])
    defaults['raw'] = json_text(defaults['raw'])
    defaults['search_text'] = searchable_text(defaults)
    return defaults


def upsert_news(db, row):
    db.execute(NEWS_WRITE, tuple(row[key] for key in NEWS_COLUMNS))
    if row['url']:
        db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)',
                   (row['id'], row['url'], row['source']))


class Library:
    def __init__(self, database):
        self.path = Path(database)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA + graph_catalog.SCHEMA)
            try:
                db.executescript(FTS_SCHEMA)
            except sqlite3.OperationalError as err:
                if 'fts5' not in str(err).lower() and 'trigram' not in str(err).lower():
                    raise
                self.fts = False
            else:
                self.fts = True
            self.refresh_search_display(db)
            if self.setting(db, 'event_index') != GROUP_REVISION:
                if not db.in_transaction:
                    db.execute('BEGIN IMMEDIATE')
                db.execute("""UPDATE news SET tier='试验登记' WHERE tier='监管原文'
                              AND source='ClinicalTrials.gov' AND url LIKE 'https://clinicaltrials.gov/study/%'""")
                refresh_groups(db)
                self.set_setting(db, 'event_index', GROUP_REVISION)

    def setup_graph(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            version = self.setting(db, 'graph_catalog')
            if version == graph_catalog.VERSION:
                return
            if version is None:
                db.execute('''DELETE FROM news_terms WHERE news_id IN
                    (SELECT id FROM news WHERE origin IN ('本地采集','手动添加'))''')
            graph_catalog.install_starter_terms(db)
            self.rebuild_graph(db)
            self.set_setting(db, 'graph_catalog', graph_catalog.VERSION)

    def rebuild_graph(self, db):
        count = graph_catalog.refresh_auto_links(db)
        self.set_setting(db, 'graph_rebuilt_at', stamp())
        return {'matched':count, **self.graph_status(db)}

    def graph_status(self, db):
        return {'terms':db.execute('SELECT count(*) FROM terms').fetchone()[0],
                'links':db.execute('SELECT count(*) FROM effective_news_terms').fetchone()[0],
                'rebuilt_at':self.setting(db, 'graph_rebuilt_at')}

    def save_term(self, db, identifier, body):
        fields = graph_catalog.term_fields(body)
        current = db.execute('SELECT layer FROM terms WHERE id=?', (identifier,)).fetchone() if identifier else None
        if identifier and current is None:
            raise ValueError('术语不存在。')
        layer = current['layer'] if current else body.get('layer')
        if layer not in ('domain','skill') or not isinstance(body.get('auto'), bool):
            raise ValueError('请选择术语类型和自动关联设置。')
        duplicate = db.execute('''SELECT 1 FROM terms WHERE id<>? AND name=? COLLATE NOCASE AND layer=? AND category=?''',
                               (identifier or '', fields['name'],layer,fields['category'])).fetchone()
        if duplicate:
            raise ValueError('该领域已有同名术语。')
        identifier = identifier or 'local-' + uuid4().hex
        db.execute('''INSERT INTO terms VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,alias=excluded.alias,category=excluded.category,
            description=excluded.description,scenario=excluded.scenario''',
            (identifier,fields['name'],fields['alias'],layer,fields['category'],fields['description'],fields['scenario'],'{}'))
        db.execute('''INSERT INTO term_preferences VALUES (?,?,1)
            ON CONFLICT(term_id) DO UPDATE SET auto=excluded.auto,edited=1''', (identifier, body['auto']))
        graph_catalog.refresh_auto_links(db, term_id=identifier)
        return {'id':identifier,**fields,'layer':layer}

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=20)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.create_function('headline_language', 4, headline_language, deterministic=True)
            yield db

    @staticmethod
    def setting(db, key, default=None):
        row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    @staticmethod
    def set_setting(db, key, value):
        db.execute('INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   (key, json_text(value)))

    def refresh_search_display(self, db):
        if self.setting(db, 'editorial_index') == INDEX_REVISION:
            return
        db.execute('BEGIN IMMEDIATE')
        if self.setting(db, 'editorial_index') == INDEX_REVISION:
            return
        rows = db.execute('SELECT id,title,event,source,topic,summary,impact,insight,url,search_text FROM news').fetchall()
        updated = ((entry, row['id']) for row in rows if (entry := searchable_text(dict(row))) != row['search_text'])
        db.executemany('UPDATE news SET search_text=? WHERE id=?', updated)
        self.set_setting(db, 'editorial_index', INDEX_REVISION)

    def find_news(self, db, *, q='', topic='', tier='', channel='', verification='', origin='', start='', end='',
                  basis='event', saved=False, queue=False, term='', order='latest', grouped=False, lang='', exclude_day='',
                  limit=30, offset=0):
        predicates, values = [], []
        q = q.strip()[:350]
        if q:
            if self.fts and len(q) >= 3:
                predicates.append('n.rowid IN (SELECT rowid FROM news_fts WHERE news_fts MATCH ?)')
                values.append('"' + q.replace('"', '""') + '"')
            else:
                predicates.append('instr(lower(n.search_text), lower(?))>0')
                values.append(q)
        for column, value in (('topic', topic), ('tier', tier), ('verification', verification), ('origin', origin)):
            if value:
                predicates.append(f'n.{column}=?')
                values.append(value)
        if lang in ('zh', 'original'):
            predicates.append(f'{NEWS_LANGUAGE}=?')
            values.append(lang)
        if exclude_day:
            predicates.append('n.event_day IS NOT ?')
            values.append(iso_day(exclude_day))
        if channel in SOURCE_GROUPS:
            choices = SOURCE_GROUPS[channel]
            predicates.append(f'n.tier IN ({", ".join("?" for _ in choices)})')
            values.extend(choices)
        date_column = 'n.added_day' if basis == 'added' else 'n.event_day'
        for operator, value in (('>=', start), ('<=', end)):
            if value:
                predicates.append(f'{date_column}{operator}?')
                values.append(iso_day(value))
        if saved:
            predicates.append("(a.favorite=1 OR a.research=1 OR a.note<>'' OR a.follow_up IS NOT NULL)")
        if queue:
            predicates.append("COALESCE(d.state,n.publish_status) IN ('待写','草稿','已审核','已发布')")
        if term:
            predicates.append('EXISTS (SELECT 1 FROM effective_news_terms nt WHERE nt.news_id=n.id AND nt.term_id=?)')
            values.append(term)
        where = ' WHERE ' + ' AND '.join(predicates) if predicates else ''
        base = f' FROM news n {NEWS_JOIN}{where}'
        group_key = 'COALESCE(em.event_id,n.id)'
        count = f'count(DISTINCT {group_key})' if grouped else 'count(*)'
        total = db.execute(f'SELECT {count}{base}', values).fetchone()[0]
        date_order = 'n.event_day' if exclude_day else date_column
        ranked = ''
        if order == 'evidence':
            ranked = '''CASE WHEN n.verification='已核实一手' AND n.url IS NOT NULL THEN 0
                            WHEN n.url IS NOT NULL THEN 1 ELSE 2 END, '''
        if order == 'domain':
            ranked = (f"CASE WHEN {NEWS_LANGUAGE}='zh' THEN 0 ELSE 1 END, "
                      f"MAX({date_order}) OVER (PARTITION BY {NEWS_LANGUAGE}, n.topic) DESC, n.topic COLLATE NOCASE, ")
        if grouped:
            base = f''' FROM news n {NEWS_JOIN} WHERE n.id IN (
                SELECT id FROM (SELECT n.id, ROW_NUMBER() OVER (
                    PARTITION BY {group_key} ORDER BY em.priority DESC,n.added_day DESC,n.id
                ) position{base}) WHERE position=1)'''
        rows = db.execute(f'SELECT {NEWS_SELECT}{base} ORDER BY {ranked}{date_order} DESC,'
                          ' n.added_day DESC,n.id LIMIT ? OFFSET ?', [*values, limit, offset])
        return {'items': [display_news(dict(row)) for row in rows], 'total': total}

    def news_detail(self, db, identifier):
        row = db.execute(f'''SELECT {NEWS_SELECT},n.impact,n.insight,n.fetched_at,
                             COALESCE(a.note,'') note,COALESCE(d.body,n.draft) draft,n.social,n.raw
                             FROM news n {NEWS_JOIN} WHERE n.id=?''', (identifier,)).fetchone()
        if row is None:
            return None
        item = display_news(dict(row))
        raw = json.loads(item.pop('raw'))
        item['source_ref'] = {key: raw[key] for key in ('工作表', '导出行', '原文链接') if key in raw}
        item['terms'] = [dict(row) for row in db.execute('''SELECT t.id,t.name,t.layer,t.category
            FROM effective_news_terms nt JOIN terms t ON t.id=nt.term_id WHERE nt.news_id=? ORDER BY t.layer,t.name''', (identifier,))]
        item['links'] = [dict(row) for row in db.execute(
            'SELECT url,label FROM evidence_links WHERE news_id=? ORDER BY url=? DESC,url', (identifier, item['url']))]
        item['event_sources'] = [display_news(dict(row)) for row in db.execute(f'''SELECT {NEWS_SELECT}
            FROM news n {NEWS_JOIN} WHERE em.event_id=? ORDER BY em.priority DESC,n.added_day DESC,n.id''',
            (item['event_id'],))] if item['event_id'] else []
        versions = {}
        for source in sorted(item['event_sources'] or [item], key=lambda source: source.get('event_day') or ''):
            for label in [*source['version_history'], source['version']]:
                if label:
                    versions[label] = None
        item['version_history'] = list(versions)
        return item

    def overview(self, db):
        current = today()
        summary = dict(db.execute('''SELECT count(*) total,
            count(*) FILTER(WHERE event_day=?) happened,
            count(*) FILTER(WHERE added_day=?) added,
            count(*) FILTER(WHERE origin='飞书 Excel') history,
            count(*) FILTER(WHERE verification<>'已核实一手') pending,
            count(*) FILTER(WHERE verification='已核实一手') verified,
            count(*) FILTER(WHERE url IS NOT NULL) linked,
            min(event_day) oldest,max(event_day) latest,max(added_day) newest_added FROM news''',
            (current, current)).fetchone())
        date_range = ((now().date() - timedelta(days=13)).isoformat(), current)
        rollup = {field: dict(db.execute(f'''SELECT {field},count(*) FROM news
            WHERE {field} BETWEEN ? AND ? GROUP BY {field}''', date_range).fetchall())
            for field in ('added_day', 'event_day')}
        summary['trend'] = [{'day': day, 'count': rollup['added_day'].get(day, 0),
                             'happened': rollup['event_day'].get(day, 0)} for day in
                            ((now().date() - timedelta(days=i)).isoformat() for i in range(13, -1, -1))]
        summary['topics'] = [dict(row) for row in db.execute(
            'SELECT topic AS name,count(*) count FROM news GROUP BY topic ORDER BY count DESC,topic')]
        for key, query in {
            'nodes': 'SELECT count(*) FROM terms',
            'edges': 'SELECT (SELECT count(*) FROM term_edges)+(SELECT count(*) FROM effective_news_terms)',
            'sources': 'SELECT count(*) FROM sources',
            'queue': f"SELECT count(*) FROM news n {ANNOTATION_JOIN} WHERE COALESCE(d.state,n.publish_status) IN ('待写','草稿','已审核')"
        }.items():
            summary[key] = db.execute(query).fetchone()[0]
        groups, members = db.execute('SELECT count(DISTINCT event_id),count(*) FROM event_members').fetchone()
        summary['event_groups'] = groups
        summary['events'] = summary['total'] - members + groups
        summary['today'] = current
        summary['import'] = self.setting(db, 'workbook_import', {})
        summary['tiers'] = [row[0] for row in db.execute('SELECT DISTINCT tier FROM news ORDER BY tier')]
        summary['verification'] = [row[0] for row in db.execute('SELECT DISTINCT verification FROM news ORDER BY verification')]
        return summary

    @staticmethod
    def terms(db, q='', layer='', limit=60, offset=0):
        params = (layer, layer, q, q, q, q)
        where = '''WHERE (?='' OR layer=?) AND (?='' OR instr(lower(name),lower(?))>0
                     OR instr(lower(alias),lower(?))>0 OR instr(lower(category),lower(?))>0)'''
        total = db.execute(f'SELECT count(*) FROM terms {where}', params).fetchone()[0]
        rows = db.execute(f'''SELECT t.id,t.name,t.alias,t.layer,t.category,t.description,
            (SELECT count(*) FROM effective_news_terms nt WHERE nt.term_id=t.id) news_count
            FROM terms t {where} ORDER BY news_count DESC,t.name,t.id LIMIT ? OFFSET ?''',
            (*params, limit, offset))
        return {'items': [dict(row) for row in rows], 'total': total}

    def term_detail(self, db, identifier):
        term = db.execute('''SELECT t.*,COALESCE(p.auto,t.layer='domain') auto
            FROM terms t LEFT JOIN term_preferences p ON p.term_id=t.id WHERE t.id=?''', (identifier,)).fetchone()
        if not term:
            return None
        result = dict(term)
        result['raw'] = json.loads(result['raw'])
        neighbors = [dict(row) for row in db.execute('''SELECT t.id,t.name,t.layer,t.category
            FROM term_edges e JOIN terms t ON t.id=CASE WHEN e.domain_id=? THEN e.skill_id ELSE e.domain_id END
            WHERE e.domain_id=? OR e.skill_id=?
            ORDER BY (SELECT count(*) FROM effective_news_terms WHERE term_id=t.id) DESC,t.name''',
            (identifier, identifier, identifier))]
        result['neighbors'] = neighbors
        result['related'] = self.find_news(db, term=identifier, order='evidence', limit=12)
        result['graph'] = neighborhood(db, result, neighbors, result['related']['items'])
        return result
