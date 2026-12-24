"""Read dated article metadata from supported public pages and news indexes."""

import re
from urllib.parse import quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, build_opener

from editorial import plain
from feed_reader import PublicRedirect, URL_LIMIT, public_url, read_feed, value_date


def google_news(query, language, region, edition):
    return 'https://news.google.com/rss/search?' + urlencode({
        'q': query, 'hl': language, 'gl': region, 'ceid': edition,
    })


SITE_SOURCES = {
    'deepseek-updates': {'name':'DeepSeek 更新公告', 'url':'https://api-docs.deepseek.com/zh-cn/updates/'},
    'vcbeat-home': {'name':'动脉网', 'url':'https://www.vbdata.cn/'},
    'bioon-home': {'name':'生物谷', 'url':'https://news.bioon.com/'},
    'yaozh-home': {'name':'药智网', 'url':'https://news.yaozh.com/'},
    'cde-home': {'name':'国家药监局药审中心', 'url':'https://www.cde.org.cn/'},
    'scmp-index': {
        'name':'南华早报 · 科技', 'url':'https://www.scmp.com/tech', 'publisher':'scmp.com',
        'feed':google_news('site:scmp.com/tech ("artificial intelligence" OR AI OR biotech) when:7d',
                           'en-HK', 'HK', 'HK:en'),
    },
    'rthk-index': {
        'name':'香港电台 · 新闻', 'url':'https://news.rthk.hk/rthk/ch/', 'publisher':'news.rthk.hk',
        'feed':google_news('site:news.rthk.hk/rthk/ch (人工智能 OR 醫療科技 OR 生物科技) when:30d',
                           'zh-HK', 'HK', 'HK:zh-Hant'),
    },
    'bydrug-index': {
        'name':'医药魔方 ByDrug', 'url':'https://bydrug.pharmcube.com/', 'publisher':'bydrug.pharmcube.com',
        'feed':google_news('site:bydrug.pharmcube.com/news/detail (AI OR 人工智能 OR 临床试验 OR 创新药) when:30d',
                           'zh-CN', 'CN', 'CN:zh-Hans'),
    },
    '36kr-research-index': {
        'name':'36氪 · AI医疗与科研', 'url':'https://36kr.com/', 'publisher':'36kr.com',
        'feed':google_news('site:36kr.com/p (AI医疗 OR AI制药 OR 晶泰科技 OR 医药融资 OR 科学智能) when:14d',
                           'zh-CN', 'CN', 'CN:zh-Hans'),
    },
    'businesswire-index': {
        'name':'Business Wire · 医药与 AI', 'url':'https://www.businesswire.com/', 'publisher':'businesswire.com',
        'feed':google_news('site:businesswire.com/news/home ("drug discovery" OR "clinical trial" OR "medical device" OR "artificial intelligence") when:7d',
                           'en-US', 'US', 'US:en'),
    },
}

DATE = r'\d{4}-\d{2}-\d{2}'
ANCHOR = re.compile(r'<a\b[^>]*\shref="([^"]+)"[^>]*>(.*?)</a>', re.I | re.S)
FIRST_P = re.compile(r'<p\b[^>]*>(.*?)</p>', re.I | re.S)


def article_link(base, href, pattern):
    parts = urlsplit(urljoin(base, href.strip()))
    if (parts.hostname == urlsplit(base).hostname and parts.port is None
            and parts.scheme in ('http', 'https') and re.fullmatch(pattern, parts.path)):
        return urlunsplit(('https', parts.hostname, parts.path, '', ''))
    return None


def article(title, link, day, summary=''):
    return {
        'title': plain(title).replace('\u200b', '')[:500], 'url': link,
        'event_day': value_date(day), 'summary': plain(summary)[:700],
    }


def deepseek(html, base):
    headings = list(re.finditer(r'<h([23])\b[^>]*\sid="([^"]+)"[^>]*>(.*?)</h\1>', html, re.I | re.S))
    day = None
    for idx, heading in enumerate(headings):
        level, anchor, title = heading.groups()
        if level == '2':
            match = re.fullmatch(rf'(?:时间|date)-({DATE})', anchor)
            day = match[1] if match else None
        elif day:
            end = headings[idx+1].start() if idx+1 < len(headings) else len(html)
            intro = FIRST_P.search(html, heading.end(), end)
            yield article(title, f'{base}#{quote(anchor)}', day, intro[1] if intro else '')


def vbdata(html, base):
    for card in re.split(r'<div class="event-card"', html)[1:]:
        title = re.search(r'<h[1-3] class="title-content"[^>]*>(.*?)</h[1-3]>', card, re.S)
        day = re.search(rf'<span class="spa2"[^>]*>\s*({DATE})\s+\d{{2}}:\d{{2}}\s*</span>', card)
        summary = re.search(r'<div class="card-summary"[^>]*>(.*?)</div>', card, re.S)
        link = next((url for href, _ in ANCHOR.findall(card)
                     if (url := article_link(base, href, r'/intelDetail/\d+|/\d{7,}'))), None)
        if title and day and link:
            yield article(title[1], link, day[1], summary[1] if summary else '')


def bioon(html, base):
    cards = re.findall(r'<div class="item-content"[^>]*>(.*?)</div>', html, re.S)
    for card in cards:
        day = re.search(rf'<span class="item-meta-item">\s*({DATE})\s*</span>', card)
        summary = FIRST_P.search(card)
        for href, title in ANCHOR.findall(card):
            if day and (link := article_link(base, href, r'/article/[a-z0-9]+\.html')):
                yield article(title, link, day[1], summary[1] if summary else '')


def yaozh(html, base):
    for href, card in ANCHOR.findall(html):
        link = article_link(base, href, r'/archive/\d+\.html')
        if not link:
            continue
        title = re.search(r'<h2 class="co_title"[^>]*>(.*?)</h2>', card, re.S)
        day = re.search(rf'<span class="co_name"[^>]*>\s*<span[^>]*>\s*({DATE})\s*</span>', card)
        summary = re.search(r'<p class="co_tit_2"[^>]*>(.*?)</p>', card, re.S)
        if title and day:
            yield article(title[1], link, day[1], summary[1] if summary else '')


def cde(html, base):
    for card in re.split(r'<div class="(?:news_roll_module_content|news_row)\b', html)[1:]:
        day = re.search(r'<(?:div class="row_date"|span)[^>]*>\s*(\d{8})\s*</(?:div|span)>', card)
        for href, title in ANCHOR.findall(card):
            if not re.search(r'药品|临床试验|审评|指导原则|注册申报|征求意见|原料药', title):
                continue
            link = article_link(base, href, r'/main/news/viewInfo(?:Common|Notice)/[0-9a-f]+')
            if day and link:
                date = day[1]
                yield article(title, link, f'{date[:4]}-{date[4:6]}-{date[6:]}')


PAGE_PARSERS = {
    'deepseek-updates': deepseek, 'vcbeat-home': vbdata, 'bioon-home': bioon,
    'yaozh-home': yaozh, 'cde-home': cde,
}


def read_page(key, url):
    request = Request(public_url(url), headers={
        'User-Agent':'LocalAINews/1.0 (public news metadata reader)', 'Accept':'text/html',
    })
    with build_opener(PublicRedirect()).open(request, timeout=14) as response:
        if response.status != 200 or urlsplit(response.geturl()).hostname != urlsplit(url).hostname:
            raise ValueError('公开网页暂时不能读取。')
        content = response.read(URL_LIMIT+1)
        charset = response.headers.get_content_charset() or 'utf-8'
    if len(content) > URL_LIMIT:
        raise ValueError('网页响应超过 4 MB。')
    return PAGE_PARSERS[key](content.decode(charset, errors='replace'), url)


def indexed_articles(source):
    for item in read_feed(source['feed'])['items']:
        publisher_host = (urlsplit(item['publisher_url'] or '').hostname or '').removeprefix('www.')
        publisher = source['publisher']
        if (publisher_host != publisher and not publisher_host.endswith('.' + publisher)) or not item['event_day']:
            continue
        if urlsplit(item['url']).hostname != 'news.google.com':
            continue
        title = item['title'].removesuffix(' - ' + item['publisher']) if item['publisher'] else item['title']
        yield {'title':title, 'url':item['url'], 'event_day':item['event_day'], 'summary':''}


def read_site(key):
    source = SITE_SOURCES.get(key) if isinstance(key, str) else None
    if source is None:
        raise ValueError('请选择已支持的公开信源。')
    indexed = 'feed' in source
    rows = indexed_articles(source) if indexed else read_page(key, source['url'])
    valid = {}
    for row in rows:
        if row['title'] and row['event_day']:
            valid.setdefault(row['url'], row)
    if not valid and not indexed:
        raise ValueError('公开版面暂未读到同时含标题、日期和链接的条目。')
    return {
        'title': source['name'], 'items': sorted(valid.values(), key=lambda row: row['event_day'], reverse=True),
        'evidence': 'Google 新闻索引' if indexed else '公开网页元数据',
    }
