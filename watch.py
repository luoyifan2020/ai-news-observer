"""Local collection settings and evidence-based media summaries."""

from datetime import timedelta
import json
from pathlib import Path
import re
import unicodedata

from editorial import display_news
from site_reader import SITE_SOURCES
from store import now, safe_url


DEFAULTS = json.loads(Path(__file__).with_name('watch_defaults.json').read_text(encoding='utf-8'))
HISTORY_REVIEW = json.loads(Path(__file__).with_name('history_sources.json').read_text(encoding='utf-8'))
API_SOURCES = {'literature': 'https://europepmc.org/', 'arxiv': 'https://arxiv.org/',
               'trials': 'https://clinicaltrials.gov/'}
SOURCE_TYPES = (*API_SOURCES, 'feed', 'site', 'bookmark')
TIERS = ('一手发布', '论文预印本', '监管原文', '媒体转述', '智库研报', '社交转述')
SETTING = 'watch_profile'
DEFAULT_CHANNELS = [{**c, 'url': API_SOURCES.get(c['type']) or c['url']} for c in DEFAULTS['channels']]


class ProfileConflict(ValueError):
    pass


def profile(library, db):
    config = library.setting(db, SETTING, {
        'revision': 0, 'topics': DEFAULTS['topics'], 'channels': DEFAULT_CHANNELS,
        'organization': {'name': '', 'aliases': [], 'keywords': []},
    })
    config.setdefault('filters', {'include': [], 'exclude': []})
    return config


def label(value, limit, field, required=True):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise ValueError(f'{field}需要为{1 if required else 0}–{limit} 字。')
    return ' '.join(value.split())


def keywords(value):
    if not isinstance(value, list) or len(value) > 30:
        raise ValueError('每组关键词最多 30 个。')
    words = {}
    for raw in value:
        word = label(raw, 80, '关键词', required=False)
        if word:
            words.setdefault(word.casefold(), word)
    return list(words.values())


def objects(body, key, maximum):
    rows = body.get(key)
    if not isinstance(rows, list) or len(rows) > maximum or any(not isinstance(x, dict) for x in rows):
        raise ValueError(f'{key} 配置无效，最多 {maximum} 项。')
    ids = [x.get('id') for x in rows]
    if any(not isinstance(x, str) or not re.fullmatch(r'[a-z0-9-]{1,80}', x) for x in ids) or len(set(ids)) != len(ids):
        raise ValueError('配置标识无效或重复。')
    return rows


def save_profile(library, db, body):
    current = profile(library, db)
    if body.get('revision') != current['revision']:
        raise ProfileConflict('配置已在另一个窗口修改。关闭当前编辑窗口，刷新页面后再保存。')
    topics = [{'id': r['id'], 'name': label(r.get('name'), 80, '领域名称'),
               'keywords': keywords(r.get('keywords')), 'enabled': r.get('enabled') is True}
              for r in objects(body, 'topics', 30)]
    if len({t['name'].casefold() for t in topics}) != len(topics):
        raise ValueError('关注领域名称不能重复。')
    topic_ids = {t['id'] for t in topics}
    sources = []
    subscriptions = set()
    for row in objects(body, 'channels', 60):
        kind, topic, tier = row.get('type'), row.get('topic', ''), row.get('tier')
        if kind not in SOURCE_TYPES or not isinstance(topic, str) or (topic and topic not in topic_ids) or tier not in TIERS:
            raise ValueError('信源的采集方式、关联领域或信源层级无效。')
        if kind in API_SOURCES and not topic:
            raise ValueError('论文与试验检索需要关联一个具体领域。')
        site = row.get('site', '') if kind == 'site' else ''
        if kind == 'site' and (not isinstance(site, str) or site not in SITE_SOURCES):
            raise ValueError('请选择可自动读取的公开站点。')
        url = API_SOURCES.get(kind) or (SITE_SOURCES[site]['url'] if site else safe_url(row.get('url')))
        if not url:
            raise ValueError('请给 RSS 或网站填写有效的 HTTP(S) 地址。')
        if kind in ('feed', 'site'):
            identity = site or url
            if identity in subscriptions:
                raise ValueError('同一订阅或站点可以关联一个领域或所有启用领域。')
            subscriptions.add(identity)
        sources.append({'id':row['id'], 'name':label(row.get('name'), 100, '信源名称'),
                        'category':label(row.get('category', ''), 40, '信源类别', required=False),
                        'type':kind, 'tier':tier, 'topic':topic, 'url':url, 'enabled':row.get('enabled') is True,
                        'match':row.get('match') is True or (kind in ('feed', 'site') and not topic), 'ai':row.get('ai') is True,
                        **({'site':site} if site else {})})
    organization = body.get('organization')
    if not isinstance(organization, dict):
        raise ValueError('机构观察配置无效。')
    filters = body.get('filters', current['filters'])
    if not isinstance(filters, dict):
        raise ValueError('订阅筛选配置无效。')
    saved = {'revision': current['revision']+1, 'topics': topics, 'channels': sources,
             'filters': {key: keywords(filters.get(key)) for key in ('include', 'exclude')},
             'organization': {'name': label(organization.get('name', ''), 80, '机构名称', required=False),
                              'aliases': keywords(organization.get('aliases', [])),
                              'keywords': keywords(organization.get('keywords', []))}}
    library.set_setting(db, SETTING, saved)
    return saved


def plan(config):
    enabled = {t['id']:t for t in config['topics'] if t['enabled']}
    for channel in config['channels']:
        if not channel['enabled'] or channel['type'] == 'bookmark':
            continue
        topic = channel.get('topic')
        domains = [enabled[topic]] if topic in enabled else list(enabled.values()) if not topic else []
        if domains and (channel['type'] in ('feed', 'site') and not channel['match'] or any(t['keywords'] for t in domains)):
            yield {**channel, 'url':API_SOURCES.get(channel['type']) or channel['url'],
                   'filters': config.get('filters', {}), 'topics':domains, 'topic':domains[0]['name'] if topic else '多个领域'}


def historical_directory(db):
    counts = {'total':0,'covered':0,'archived':0}
    visible = []
    for row in db.execute('SELECT * FROM sources ORDER BY name'):
        counts['total'] += 1
        name = row['name']
        if name in HISTORY_REVIEW['covered']:
            counts['covered'] += 1
        elif name in HISTORY_REVIEW['archived']:
            counts['archived'] += 1
        else:
            visible.append({**dict(row), **HISTORY_REVIEW['reference'].get(name,{})})
    return visible, counts


def hits(words, text):
    haystack = unicodedata.normalize('NFKC', text).casefold()
    matched = []
    for original in words:
        word = unicodedata.normalize('NFKC', original).casefold()
        if not word:
            continue
        if word.isascii():
            found = re.search(r'(?<![a-z0-9])' + re.escape(word) + r'(?![a-z0-9])', haystack)
        else:
            found = word in haystack
        if found:
            matched.append(original)
    return matched


def media_scan(db, config):
    end = now().date()
    recent = (end-timedelta(days=6)).isoformat()
    start = (end-timedelta(days=13)).isoformat()
    rows = db.execute('''SELECT n.id,n.title,n.event,n.event_day,n.added_day,n.source,n.tier,n.topic,
        n.verification,n.url,n.evidence,n.summary,n.origin,COALESCE(em.event_id,n.id) event_key
        FROM news n LEFT JOIN event_members em ON em.news_id=n.id
        WHERE n.tier IN ('媒体转述','智库研报') AND n.event_day BETWEEN ? AND ?
        ORDER BY n.event_day DESC,n.id''', (start, end.isoformat())).fetchall()
    domains = [(t, set(), set(), set()) for t in config['topics'] if t['enabled']]
    words = dict.fromkeys(word for domain, *_ in domains for word in domain['keywords'])
    word_counts = {word: (set(), set()) for word in words}
    organization = config['organization']
    names = [organization['name'],*organization['aliases']] if organization['name'] else organization['aliases']
    signals = {}
    current_events, current_outlets = set(), set()
    for row in rows:
        item = display_news(dict(row))
        event_key = row['event_key']
        is_recent = row['event_day'] >= recent
        text = f'{row["title"]}\n{row["summary"]}\n{item["headline"]}'
        matched = set(hits(words, text))
        for word in matched:
            word_counts[word][0 if is_recent else 1].add(event_key)
        for domain, current, prior, outlets in domains:
            if row['topic'] == domain['name'] or not matched.isdisjoint(domain['keywords']):
                (current if is_recent else prior).add(event_key)
                if is_recent:
                    outlets.add(item['source_label'])
        if not is_recent:
            continue
        current_events.add(event_key)
        current_outlets.add(item['source_label'])
        if not organization['name'] or signals.get(event_key, {}).get('kind') == '文中提及':
            continue
        mentioned = hits(names, text)
        overlap = hits(organization['keywords'], text)
        if mentioned or (overlap and event_key not in signals):
            signals[event_key] = {'news':item, 'kind':'文中提及' if mentioned else '话题重合',
                                  'matches':(mentioned or overlap)[:4]}
    counts = [{'name':t['name'], 'count':len(a), 'previous':len(b), 'outlets':len(s)} for t,a,b,s in domains]
    counts.sort(key=lambda row: (row['count'], row['outlets']), reverse=True)
    trends = [{'name':word, 'count':len(a), 'previous':len(b)} for word,(a,b) in word_counts.items() if a]
    trends.sort(key=lambda row: (row['count']-row['previous'], row['count']), reverse=True)
    related = sorted(signals.values(), key=lambda row: (row['kind'] != '文中提及', row['news']['id']))
    return {'start':recent, 'end':end.isoformat(), 'total':len(current_events), 'topics':counts,
            'outlets':sorted(current_outlets), 'trends':trends[:12],
            'organization':organization['name'], 'signals':related[:12]}
