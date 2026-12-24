from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from events import refresh_groups, title_key
from feed_reader import read_feed
from graph_catalog import refresh_auto_links
from site_reader import read_site
from store import canonical_url, event_fingerprint, now, prepare_news, safe_url, stable_id, upsert_news
import watch


ATOM = {'atom': 'http://www.w3.org/2005/Atom'}
EUROPE_PMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
ARXIV_RSS = 'https://rss.arxiv.org/rss/cs.LG'
QUERY_AI = ('artificial intelligence', 'machine learning', 'deep learning',
            'foundation model', 'large language model')


def download(endpoint, params):
    url = endpoint + '?' + urlencode(params)
    request = Request(url, headers={'User-Agent': 'LocalAINews/1.0 (public research metadata reader)',
                                    'Accept': 'application/json, application/atom+xml'})
    with urlopen(request, timeout=14) as response:
        data = response.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError('响应超过 4 MB')
    return data


def search_terms(channel, prefix=''):
    groups = [channel['topics'][0]['keywords']]
    if channel.get('ai'):
        groups.append(QUERY_AI)
    return ' AND '.join('(' + ' OR '.join(prefix + json.dumps(item, ensure_ascii=False) for item in group) + ')'
                        for group in groups)


def clean_text(raw):
    from html import unescape
    text = re.sub(r'</?[A-Za-z][A-Za-z0-9]*\b[^>]{0,200}>', ' ', unescape(raw or ''))
    return ' '.join(text.split())


def refine_topic(topic, title):
    if topic == 'AI制药' and re.search(r'\b(?:batter(?:y|ies)|cathode|electrocatalysis|perovskite)\b', title, re.I):
        return 'AI for Science'
    return topic


def europe_pmc(channel, start, end):
    query = f'{search_terms(channel, "TITLE_ABS:")} AND FIRST_PDATE:[{start} TO {end}]'
    result = json.loads(download(EUROPE_PMC, {'query': query, 'format': 'json', 'resultType': 'core',
                                              'pageSize': 20, 'sort': 'FIRST_PDATE_D desc'}))
    for row in result['resultList']['result']:
        source, code = row.get('source'), row.get('id')
        date = row.get('firstPublicationDate')
        doi = row.get('doi')
        link = f'https://doi.org/{doi}' if doi else f'https://europepmc.org/article/{source}/{code}'
        abstract = clean_text(row.get('abstractText'))
        yield dict(title=clean_text(row.get('title')), event_day=date, url=link,
                   source=row.get('journalTitle') or row.get('journalInfo', {}).get('journal', {}).get('title') or 'Europe PMC',
                   tier='论文预印本' if source == 'PPR' else '一手发布',
                   evidence='仅摘要 / 元数据' if abstract else '出版元数据', summary=abstract[:2000],
                   raw={'doi': doi or '', 'public_id': code or '', 'index': 'Europe PMC'})


def arxiv(channel, start, end):
    lower, upper = start.replace('-', ''), end.replace('-', '')
    query = f'{search_terms(channel, "all:")} AND submittedDate:[{lower}0000 TO {upper}2359]'
    root = ElementTree.fromstring(download('https://export.arxiv.org/api/query', {
        'search_query': query, 'start': 0, 'max_results': 20, 'sortBy': 'submittedDate', 'sortOrder': 'descending'}))
    for entry in root.findall('atom:entry', ATOM):
        link = entry.findtext('atom:id', '', ATOM).replace('http://arxiv.org/', 'https://arxiv.org/')
        if '/abs/' not in link:
            if 'api/errors' in link:
                raise ValueError(clean_text(entry.findtext('atom:summary', '', ATOM))[:180])
            continue
        link = re.sub(r'v\d+$', '', link)
        yield dict(title=clean_text(entry.findtext('atom:title', '', ATOM)),
                   event_day=entry.findtext('atom:published', '', ATOM)[:10], url=link,
                   source='arXiv', tier='论文预印本', evidence='仅摘要 / 元数据',
                   summary=clean_text(entry.findtext('atom:summary', '', ATOM))[:2000],
                   raw={'index': 'arXiv'})


def clinical_trials(channel, start, end):
    query = f'AREA[LastUpdatePostDate]RANGE[{start}, {end}] AND {search_terms(channel)}'
    result = json.loads(download('https://clinicaltrials.gov/api/v2/studies', {
        'query.term': query, 'pageSize': 20, 'sort': 'LastUpdatePostDate:desc'}))
    for row in result['studies']:
        protocol = row['protocolSection']
        identity, status = protocol['identificationModule'], protocol['statusModule']
        nct = identity['nctId']
        date = status.get('lastUpdatePostDateStruct', {}).get('date')
        abstract = clean_text(protocol.get('descriptionModule', {}).get('briefSummary'))
        yield dict(title=identity['briefTitle'], event_day=date, url=f'https://clinicaltrials.gov/study/{nct}',
                   source='ClinicalTrials.gov', tier='监管原文', evidence='登记更新 / 摘要',
                   summary=abstract[:2000], raw={'nct': nct, 'status': status.get('overallStatus', '')})


def rss(channel, start, end):
    yield from published_items(read_feed(channel['url'])['items'], channel, start, end)


def web(channel, start, end):
    result = read_site(channel['site'])
    yield from published_items(result['items'], channel, start, end, evidence=result['evidence'])


def published_items(items, channel, start, end, evidence=None):
    for item in items:
        day = item['event_day']
        if day and not start <= day <= end:
            continue
        topics = channel['topics']
        topic = topics[0]
        if channel['match']:
            content = f'{item["title"]}\n{item["summary"]}'
            scores = [(len(watch.hits(domain['keywords'], content)), domain) for domain in topics]
            count, topic = max(scores, key=lambda pair: pair[0])
            if not count:
                continue
        yield {**item, 'topic':topic['name'], 'source':channel['name'], 'tier':channel['tier'],
               'evidence':evidence or ('RSS 摘要' if item['summary'] else 'RSS 标题'), 'raw':{}}


def poll_channel(channel, start, end):
    reader = {'literature': europe_pmc, 'arxiv': arxiv, 'trials': clinical_trials, 'feed':rss, 'site':web}[channel['type']]
    result = {key: channel[key] for key in ('id', 'name', 'topic', 'type')}
    result['filtered'] = 0

    try:
        try:
            records = select_records(reader(channel, start, end), start, end, allow_undated=channel['type'] == 'feed',
                                     filters=channel.get('filters'), stats=result)
        except (OSError, ElementTree.ParseError):
            if channel['type'] != 'arxiv':
                raise
            fallback = {**channel, 'url':ARXIV_RSS, 'name':'arXiv', 'match':True, 'tier':'论文预印本'}
            records = select_records(rss(fallback, start, end), start, end, filters=channel.get('filters'), stats=result)
            result['note'] = '检索接口暂不可用，本轮从官方 cs.LG 订阅取数。'
    except (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError) as err:
        return {**result, 'error': str(err)[:240], 'hits': 0, 'added': 0, 'duplicates': 0}, []
    return {**result, 'error': '', 'hits': len(records), 'added': 0, 'duplicates': 0}, records


def select_records(rows, start, end, *, allow_undated=False, filters=None, stats=None):
    required = (filters or {}).get('include')
    excluded = (filters or {}).get('exclude')
    records = []
    filtered = 0
    for row in rows:
        day = row['event_day']
        if not row['title'] or not safe_url(row['url']):
            continue
        if not (start <= day <= end if day else allow_undated):
            continue
        if required or excluded:
            content = f'{row["title"]}\n{row.get("summary") or ""}'
            if ((required and not watch.hits(required, content)) or
                    (excluded and watch.hits(excluded, content))):
                filtered += 1
                continue
        records.append(row)
        if len(records) == 30:
            break
    if stats is not None:
        stats['filtered'] = filtered
    return records


def store_candidate(db, row):
    candidates = db.execute('''SELECT id,title,event_day FROM news WHERE id=? OR url_key=?
                               ORDER BY event_day DESC,id''', (row['id'], row['url_key']))
    key = title_key(row['title'])
    existing = next((item for item in candidates if item['id'] == row['id'] or
                    (title_key(item['title']) == key and
                     (row['source'] != 'ClinicalTrials.gov' or item['event_day'] == row['event_day']))), None)
    if existing:
        if row['url']:
            db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)',
                       (existing['id'], row['url'], row['source']))
        return existing['id'], False

    upsert_news(db, row)
    return row['id'], True


def collect(library, *, days=7):
    end = now().date()
    start = end - timedelta(days=days - 1)
    with library.connect() as db:
        channels = list(watch.plan(watch.profile(library, db)))
    if not channels:
        raise ValueError('请先在「信源与采集」启用至少一个采集信源和对应领域。')
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(poll_channel, channel, start.isoformat(), end.isoformat()) for channel in channels]
        harvested = [future.result() for future in futures]

    with library.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        new_ids = set()
        for result, records in harvested:
            for candidate in records:
                day, link, title = candidate['event_day'], candidate['url'], candidate['title']
                topic = candidate.pop('topic', result['topic'])
                if result['id'] == 'epmc-drug':
                    topic = refine_topic(topic, title)
                fingerprint = event_fingerprint(title, topic, day)
                if result['type'] == 'site':
                    identifier = stable_id('site', canonical_url(link), urlsplit(link).fragment)
                elif result['type'] == 'feed':
                    identifier = stable_id('rss', canonical_url(link))
                else:
                    identifier = stable_id('auto', link, day)
                candidate['raw']['channel_id'] = result['id']
                row = prepare_news(id=identifier, topic=topic, fingerprint=fingerprint, origin='本地采集', **candidate)
                news_id, is_new = store_candidate(db, row)
                result['added' if is_new else 'duplicates'] += 1
                if is_new:
                    new_ids.add(news_id)
        if new_ids:
            refresh_auto_links(db, news_ids=new_ids)
            refresh_groups(db)

    channels = [result for result, _ in harvested]
    return {'channels': channels, 'start': start.isoformat(), 'end': end.isoformat(),
            'added': sum(row['added'] for row in channels), 'duplicates': sum(row['duplicates'] for row in channels),
            'errors': sum(bool(row['error']) for row in channels)}


def save_manual(library, data):
    from store import iso_day

    url = safe_url(data.get('url'))
    title = str(data.get('title') or '').strip()
    topic = str(data.get('topic') or '').strip()
    if not url or not title or not topic:
        raise ValueError('请输入标题、主题和有效的 HTTP(S) 链接。')
    if len(title) > 450 or len(topic) > 80:
        raise ValueError('标题或主题过长。')
    date = iso_day(data.get('event_day'))
    tier = data.get('tier', '社交转述')
    if tier not in watch.TIERS:
        raise ValueError('请选择有效的信源层级。')
    row = prepare_news(id=stable_id('manual', canonical_url(url), title_key(title)), title=title, event_day=date,
                       source=str(data.get('source') or urlsplit(url).hostname)[:120], topic=topic, url=url,
                       evidence='手动线索', tier=tier, summary=str(data.get('summary') or '').strip()[:3000],
                       origin='手动添加', fingerprint=event_fingerprint(title, topic, date))
    with library.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        identifier, added = store_candidate(db, row)
        if added:
            refresh_auto_links(db, news_ids={identifier})
            refresh_groups(db)
    return {'id': identifier, 'added': added}
