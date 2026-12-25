from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.client import HTTPException
import json
import re
import threading
import time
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


PAGE_SIZE = 20
MAX_PAGES = 5
ARXIV_API = 'https://export.arxiv.org/api/query'
TRIALS_API = 'https://clinicaltrials.gov/api/v2/studies'
_arxiv_lock = threading.Lock()
_arxiv_next = 0.0


def download(endpoint, params):
    # Multiple templates may use the same arXiv API. Space requests across workers.
    global _arxiv_next
    if endpoint == ARXIV_API:
        with _arxiv_lock:
            delay = _arxiv_next - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            try:
                return _download(endpoint, params)
            finally:
                _arxiv_next = time.monotonic() + 3
    return _download(endpoint, params)


def _download(endpoint, params):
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


def _limit(stats, reason):
    stats['limited'] = True
    stats['note'] = reason + '，可能还有更多。'


def _pages(channel, endpoint, params):
    """Use provider pagination, never infer completeness from accepted item count."""
    stats = channel.get('_stats', {})
    cursor, seen, count = '*', set(), 0
    for page in range(1, MAX_PAGES + 1):
        if endpoint == ARXIV_API:
            data = download(endpoint, dict(params, start=count, max_results=PAGE_SIZE))
            root = ElementTree.fromstring(data)
            if root.tag != '{' + ATOM['atom'] + '}feed':
                raise ValueError('arXiv 返回了非 Atom 内容。')
            rows = root.findall('atom:entry', ATOM)
            total = root.findtext('{*}totalResults')
            token = count + len(rows)
        elif endpoint == EUROPE_PMC:
            data = json.loads(download(endpoint, dict(params, pageSize=PAGE_SIZE, cursorMark=cursor)))
            rows = data['resultList']['result']
            total = data.get('hitCount')
            token = data.get('nextCursorMark')
        else:
            data = json.loads(download(endpoint, dict(params, pageSize=PAGE_SIZE, countTotal='true',
                                                        **({'pageToken': cursor} if page > 1 else {}))))
            rows = data['studies']
            total = data.get('totalCount')
            token = data.get('nextPageToken')
        stats['pages'] = page
        if total is not None:
            total = int(total)
            stats['reported_total'] = total
        count += len(rows)
        stats['received'] = count
        yield from rows

        if total is not None and count >= total:
            return
        if not rows:
            if total is not None and count < total:
                _limit(stats, '接口提前返回空页')
            return
        if endpoint == ARXIV_API and total is None and len(rows) < PAGE_SIZE:
            return
        if not token or token == cursor or token in seen:
            if total is not None or len(rows) >= PAGE_SIZE or (token and token in seen):
                _limit(stats, '接口未提供有效的下一页')
            return
        if page == MAX_PAGES:
            _limit(stats, f'返回已达本轮 {MAX_PAGES} 页上限')
            return
        seen.add(cursor)
        cursor = token


def europe_pmc(channel, start, end):
    query = f'{search_terms(channel, "TITLE_ABS:")} AND FIRST_PDATE:[{start} TO {end}]'
    params = {'query': query, 'format': 'json', 'resultType': 'core', 'sort': 'FIRST_PDATE_D desc'}
    for row in _pages(channel, EUROPE_PMC, params):
        source, code = row.get('source'), row.get('id')
        date = row.get('firstPublicationDate')
        doi = row.get('doi')
        if not doi and not (source and code):
            continue
        link = f'https://doi.org/{doi}' if doi else f'https://europepmc.org/article/{source}/{code}'
        journal = row.get('journalTitle') or row.get('journalInfo', {}).get('journal', {}).get('title')
        abstract = clean_text(row.get('abstractText'))
        yield dict(title=clean_text(row.get('title')), event_day=date, url=link,
                   source=journal or 'Europe PMC',
                   tier='论文预印本' if source == 'PPR' else '一手发布',
                   evidence='仅摘要 / 元数据' if abstract else '出版元数据', summary=abstract[:2000],
                   raw={'doi': doi or '', 'public_id': code or '', 'index': 'Europe PMC',
                        'version': '预印本' if source == 'PPR' else '期刊发表' if journal else '文献记录'})


def arxiv(channel, start, end):
    lower, upper = start.replace('-', ''), end.replace('-', '')
    query = f'{search_terms(channel, "all:")} AND submittedDate:[{lower}0000 TO {upper}2359]'
    params = {'search_query': query, 'sortBy': 'submittedDate', 'sortOrder': 'descending'}
    for entry in _pages(channel, ARXIV_API, params):
        link = entry.findtext('atom:id', '', ATOM).replace('http://arxiv.org/', 'https://arxiv.org/')
        if '/abs/' not in link:
            if 'api/errors' in link:
                raise ValueError(clean_text(entry.findtext('atom:summary', '', ATOM))[:180])
            continue
        version = re.search(r'v[0-9]+$', link)
        link = link[:version.start()] if version else link
        doi = entry.findtext('{http://arxiv.org/schemas/atom}doi') or ''
        yield dict(title=clean_text(entry.findtext('atom:title', '', ATOM)),
                   event_day=entry.findtext('atom:published', '', ATOM)[:10], url=link,
                   source='arXiv', tier='论文预印本', evidence='仅摘要 / 元数据',
                   summary=clean_text(entry.findtext('atom:summary', '', ATOM))[:2000],
                   raw={'index': 'arXiv', 'public_id': 'arXiv:' + link.split('/abs/')[-1],
                        'version': '预印本 ' + version.group() if version else '预印本',
                        'published_doi': doi.strip(), 'updated': entry.findtext('atom:updated', '', ATOM)[:10]})


def clinical_trials(channel, start, end):
    query = f'AREA[LastUpdatePostDate]RANGE[{start}, {end}] AND {search_terms(channel)}'
    for row in _pages(channel, TRIALS_API, {'query.term': query, 'sort': 'LastUpdatePostDate:desc'}):
        protocol = row['protocolSection']
        identity, status = protocol['identificationModule'], protocol['statusModule']
        nct = identity['nctId']
        date = status.get('lastUpdatePostDateStruct', {}).get('date')
        abstract = clean_text(protocol.get('descriptionModule', {}).get('briefSummary'))
        yield dict(title=identity['briefTitle'], event_day=date, url=f'https://clinicaltrials.gov/study/{nct}',
                   source='ClinicalTrials.gov', tier='试验登记', evidence='登记更新 / 摘要',
                   summary=abstract[:2000], raw={'nct': nct, 'status': status.get('overallStatus', ''), 'version': f'登记更新 {date}'})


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
                if '_stats' in channel:
                    channel['_stats']['filtered'] += 1
                continue
        yield {**item, 'topic':topic['name'], 'source':channel['name'], 'tier':channel['tier'],
               'evidence':evidence or ('RSS 摘要' if item['summary'] else 'RSS 标题'), 'raw':{}}


def poll_channel(channel, start, end):
    reader = {'literature': europe_pmc, 'arxiv': arxiv, 'trials': clinical_trials, 'feed': rss, 'site': web}[channel['type']]
    result = {key: channel[key] for key in ('id', 'name', 'topic', 'type')}
    result.update(filtered=0, added=0, duplicates=0, pages=0, limited=False, error='')
    channel = {**channel, '_stats': result}
    records = []
    errors = (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, ElementTree.ParseError)
    try:
        select_records(reader(channel, start, end), start, end, allow_undated=channel['type'] == 'feed',
                       filters=channel.get('filters'), stats=result, records=records,
                       limit=PAGE_SIZE * MAX_PAGES if channel['type'] in watch.API_SOURCES else 30)
        if channel['type'] not in watch.API_SOURCES:
            result['pages'] = 1
    except errors as err:
        result['error'] = str(err)[:240] or type(err).__name__
        if result['pages']:
            _limit(result, '未能完成分页，已保留已读取的结果')
        elif channel['type'] == 'arxiv' and isinstance(err, (OSError, ElementTree.ParseError)):
            fallback = {**channel, 'url': ARXIV_RSS, 'name': 'arXiv', 'match': True, 'tier': '论文预印本'}
            try:
                select_records(rss(fallback, start, end), start, end, filters=channel.get('filters'),
                               stats=result, records=records)
                result['pages'] = 1
                _limit(result, '检索接口不可用，仅从 cs.LG 订阅取数')
            except errors as fallback_err:
                result['note'] = f'备用订阅也不可用，{str(fallback_err)[:120]}'
    for row in records:
        content = f'{row["title"]}\n{row.get("summary") or ""}'
        topic = row.get('topic', channel['topic'])
        words = [w for t in channel['topics'] if t['name'] == topic for w in t['keywords']]
        words.extend((channel.get('filters') or {}).get('include', []))
        row.setdefault('raw', {}).update(channel_id=channel['id'], channel_names=[channel['name']],
                                         matched_words=watch.hits(dict.fromkeys(words), content))
    result['hits'] = len(records)
    return result, records


def select_records(rows, start, end, *, allow_undated=False, filters=None, stats=None, records=None, limit=30):
    required = (filters or {}).get('include')
    excluded = (filters or {}).get('exclude')
    if records is None:
        records = []
    if stats is None:
        stats = {}
    stats.setdefault('filtered', 0)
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
                stats['filtered'] += 1
                continue
        if len(records) == limit:
            _limit(stats, f'返回已达本轮 {limit} 条上限')
            break
        records.append(row)
    return records


def _merge_metadata(db, existing, row):
    # Merge duplicate provenance without overwriting the original source, annotations or date of intake.
    previous = json.loads(existing['raw'])
    new = json.loads(row['raw'])
    merged = dict(previous)
    for key in ('channel_names', 'matched_words'):
        if new.get(key):
            merged[key] = list(dict.fromkeys([*previous.get(key, []), *new[key]]))[:100]
    if new.get('version'):
        old_version, latest = previous.get('version'), new['version']
        history = list(dict.fromkeys([*previous.get('version_history', []), old_version, latest]))
        history = [item for item in history if item]
        if all(re.fullmatch(r'预印本 v[0-9]+', item) for item in history):
            history.sort(key=lambda label: int(label.split('v')[-1]))
        merged.update(version=history[-1], version_history=history)
    for key in ('nct', 'doi', 'public_id', 'published_doi', 'index'):
        if new.get(key):
            merged[key] = new[key]
    version_updated = (previous.get('index') == new.get('index') == 'arXiv'
                       and merged.get('version') == new.get('version') != previous.get('version'))
    if version_updated:
        merged['updated'] = new.get('updated', '')
        merged['matched_words'] = new.get('matched_words', [])
        db.execute("""UPDATE news SET title=?,summary=?,search_text=?,fingerprint=?,fetched_at=? WHERE id=?""",
                   (row['title'], row['summary'], row['search_text'], row['fingerprint'], row['fetched_at'], existing['id']))
    if previous != merged:
        db.execute('UPDATE news SET raw=? WHERE id=?', (json.dumps(merged, ensure_ascii=False), existing['id']))
    return version_updated or previous.get('published_doi') != merged.get('published_doi')


def store_candidate(db, row, changed=None):
    candidates = db.execute('''SELECT id,title,event_day,raw FROM news WHERE id=? OR url_key=?
                               ORDER BY event_day DESC,id''', (row['id'], row['url_key']))
    key = title_key(row['title'])
    existing = next((item for item in candidates if item['id'] == row['id'] or
                    (title_key(item['title']) == key and
                     (row['source'] != 'ClinicalTrials.gov' or item['event_day'] == row['event_day']))), None)
    if not existing:
        upsert_news(db, row)
    news_id = existing['id'] if existing else row['id']
    meta = json.loads(row['raw'])
    if meta.get('index') == 'arXiv' and row['url']:
        suffix = re.fullmatch(r'预印本 (v[0-9]+)', meta.get('version', ''))
        if suffix:
            db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)',
                       (news_id, row['url'] + suffix.group(1), 'arXiv ' + suffix.group(1)))
        if re.fullmatch(r'10[.][0-9]{4,9}/[^\s]+', meta.get('published_doi', '')):
            doi_url = safe_url('https://doi.org/' + meta['published_doi'])
            if doi_url:
                db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)',
                           (news_id, doi_url, 'arXiv 标注的关联 DOI'))
    if existing:
        if row['url']:
            db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)',
                       (existing['id'], row['url'], row['source']))
        if _merge_metadata(db, existing, row):
            if changed is not None:
                changed.add(news_id)
            else:
                refresh_groups(db)
    return news_id, not existing


def channel_status(row):
    if row['error']:
        return '部分失败' if row['pages'] else '失败'
    if row['added']:
        return '新增'
    if row['duplicates']:
        return '已去重'
    return '全部过滤' if row['filtered'] else '成功零条'


def collect(library, *, days=7, retry=None):
    today = now().date()
    start = retry['start'] if retry else (today - timedelta(days=days - 1)).isoformat()
    end = retry['end'] if retry else today.isoformat()
    with library.connect() as db:
        channels = list(watch.plan(watch.profile(library, db)))
    if retry:
        channels = [c for c in channels if c['id'] in retry['ids']]
        if not channels:
            raise ValueError('失败的通道已停用或删除，请重新采集。')
    if not channels:
        raise ValueError('请先在「信源与采集」启用至少一个采集信源和对应领域。')
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(poll_channel, channel, start, end) for channel in channels]
        harvested = [future.result() for future in futures]

    with library.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        changed = set()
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
                news_id, is_new = store_candidate(db, row, changed)
                result['added' if is_new else 'duplicates'] += 1
                if is_new:
                    changed.add(news_id)
        if changed:
            refresh_auto_links(db, news_ids=changed)
            refresh_groups(db)

    channels = [result for result, _ in harvested]
    for row in channels:
        row['status'] = channel_status(row)
    errors = sum(bool(row['error']) for row in channels)
    return {'channels': channels, 'start': start, 'end': end, 'retry_of': retry['id'] if retry else None,
            'added': sum(row['added'] for row in channels), 'duplicates': sum(row['duplicates'] for row in channels),
            'errors': errors, 'success': len(channels) - errors, 'limited': sum(row['limited'] for row in channels),
            'empty': sum(row['status'] == '成功零条' for row in channels),
            'filtered': sum(row['status'] == '全部过滤' for row in channels),
            'deduped': sum(row['status'] == '已去重' for row in channels)}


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
