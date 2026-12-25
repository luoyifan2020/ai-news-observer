"""Public-facing text derived from the saved title, summary and attribution."""

from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


_TITLE_FILE = Path(__file__).with_name('headlines_zh.json')
_TITLE_BYTES = _TITLE_FILE.read_bytes()
LOCAL_HEADLINES = json.loads(_TITLE_BYTES)
INDEX_REVISION = '2-' + sha256(_TITLE_BYTES).hexdigest()
HAN = re.compile(r'[\u3400-\u9fff]')
URL = re.compile(r'https?://[^\s<>()\[\]{}，。；、（）《》]+', re.I)
DATE = re.compile(r'(?:\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?|\d{1,2}月\s*\d{1,2}日)')
NUMBERING = re.compile(r'^(?:[①-⑳]|[\[【（(][①-⑳\d一二三四五]+[】\]）)]|[\d一二三四五]+[、.])\s*')
TITLE_LIMIT = 56
SOURCE_LIMIT = 27

TOPIC_LABELS = {'AI for Science': 'AI 科研', 'AI for Biology': 'AI 生物学',
                'AI医疗': 'AI 医疗', 'AI制药': 'AI 制药', '资本和投融资': '投融资'}
SOURCE_GROUPS = {
    'primary': ('一手发布', '论文预印本', '监管原文', '试验登记'),
    'media': ('媒体转述', '智库研报'),
    'social': ('社交转述',),
}
SOURCE_ALIASES = (
    ('谷歌官方博客', r'blog\.google|google\s*官方博客|google[^/]{0,12}the keyword'),
    ('韩国 Newsis', r'\bnewsis\b|뉴시스'),
    ('韩国 DigitalToday', r'\bdigital\s*today\b|디지털투데이'),
    ('苏格兰政府', r'\bscottish government\b|^苏格兰政府'),
    ('英国政府', r'^\s*(?:gov\.uk\b|英国政府)'),
    ('Business Wire', r'^\s*business\s*wire\b'),
    ('PR Newswire', r'^\s*pr\s*newswire\b'),
    ('Fierce Biotech', r'^\s*fierce\s*biotech\b'),
    ('医药魔方', r'^\s*(?:医药魔方|bydrug)'),
    ('东方财富', r'^\s*(?:财富号|东方财富)'),
    ('动脉网', r'^\s*(?:动脉网|vcbeat)'),
    ('癌度', r'^\s*癌度'),
    ('美国 FDA', r'^\s*(?:美国\s*)?fda\b|^\s*accessdata'),
    ('国家药监局', r'^\s*(?:国家药监局|国家药品监督管理局|nmpa\b)'),
    ('欧洲药品管理局', r'^\s*ema(?:\b|药品)'),
    ('ClinicalTrials.gov', r'^\s*clinicaltrials\.gov\b'),
    ('Europe PMC', r'^\s*europe\s*pmc\b'),
    ('arXiv', r'^\s*arxiv\b'),
    ('bioRxiv', r'^\s*biorxiv\b'),
    ('medRxiv', r'^\s*medrxiv\b'),
    ('npj Digital Medicine', r'^\s*(?:nature\s+)?npj\s+digital\s+medicine'),
    ('临床化学与检验医学', r'^\s*clinical chemistry and laboratory medicine$'),
)


def has_chinese(text):
    return bool(HAN.search(text or ''))


def plain(text):
    stripped = re.sub(r'</?[A-Za-z][A-Za-z0-9]*\b[^>]{0,160}>', '', unescape(text or ''))
    return ' '.join(stripped.split()).strip()


def clean_heading(value):
    value = NUMBERING.sub('', plain(value))
    value = re.sub(r'[（(][^()（）]{0,55}[가-힣][^()（）]{0,55}[)）]', '', value)
    return value.strip(' \t。；;：:，,｜|')


def clean_source(value, url=None):
    raw = plain(value)
    for label, pattern in SOURCE_ALIASES:
        if re.search(pattern, raw, re.I):
            return label
    text = URL.sub('', raw)
    text = re.sub(r'(?<![\w.])[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s）),；]+)', '', text)
    text = re.sub(r'[（(]\s*(?:\d{4}[-/.年]|\d{1,2}月)[^（）()]{0,30}[）)]', '', text)
    text = re.sub(r'[（(]\s*(?:韩文版|英文版|中文版|中文|原文)[^（）()]{0,25}[）)]', '', text)
    text = DATE.sub('', text)
    text = re.split(r'\s+(?:报道|新闻稿|公告|官网)\s*$', text)[0]
    text = re.split(r'\s*[/／;；|｜]\s*', text, maxsplit=1)[0].strip(' ·、-（(）) ：:，,')
    if not text and url:
        text = (urlsplit(url).hostname or '').removeprefix('www.')
    return shortened(text, SOURCE_LIMIT) if text else '来源待补'


def attribution_url(source):
    match = URL.search(source or '')
    if match:
        url = match.group().rstrip('.,;!?')
    else:
        # This host is used in the export both as a URL and as a bare attribution path.
        bare = re.search(r'\bblog\.google/[^\s（）()；，]+', source or '', flags=re.I)
        url = 'https://' + bare.group() if bare else ''
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ('http', 'https') and parts.hostname and not parts.username and not parts.password
    except ValueError:
        return None
    return url if valid else None


def shortened(text, max_length):
    if len(text) <= max_length:
        return text
    floor = max_length - min(12, max_length // 3)
    separators = [m.start() for m in re.finditer(r'[\s、，,（(]', text[:max_length]) if m.start() >= floor]
    cut = separators[-1] if separators else max_length - 1
    return text[:cut].rstrip(' 、，,（(-—') + '…'


def clauses(text):
    """Split on editorial separators, leaving punctuation inside bracketed names intact."""
    depth = 0
    segments = []
    start = 0
    for index, char in enumerate(text):
        if char in '（(【[《':
            depth += 1
        elif char in '）)】]》':
            depth = max(0, depth - 1)
        elif depth == 0 and char in '。！？；;：:｜|—':
            part = text[start:index].strip()
            if part:
                segments.append(part)
            start = index + 1
    if part := text[start:].strip():
        segments.append(part)
    return segments


def concise_chinese(title):
    segments = clauses(title)
    if len(title) <= TITLE_LIMIT or not segments:
        return title
    first = segments[0]
    if len(segments) > 1 and (len(first) < 12 or not has_chinese(first) or
                              first.endswith(('披露', '指出', '报道', '消息', '宣布', '公布'))):
        first = f'{first}：{segments[1]}'
    first = re.sub(r'[（(][^（）()]{16,70}[）)]', '', first).strip()
    if len(first) > TITLE_LIMIT:
        prefix = re.split(r'[，,](?!\d)', first[:TITLE_LIMIT])[0]
        if len(prefix) >= 20 and len(prefix) < TITLE_LIMIT:
            return prefix
    return shortened(first, TITLE_LIMIT)


def display_headline(identifier, title, event, summary):
    if headline := LOCAL_HEADLINES.get(identifier):
        return headline
    raw_title, event, summary = map(clean_heading, (title, event, summary))
    chosen = next((s for s in (raw_title, event, summary) if has_chinese(s)), None)
    return concise_chinese(chosen) if chosen else shortened(raw_title, 110) or '未命名资讯'


def headline_language(identifier, title, event, summary):
    return 'zh' if has_chinese(display_headline(identifier, title, event, summary)) else 'original'


def presentation(row):
    summary = clean_heading(row.get('summary'))
    headline = display_headline(row['id'], row.get('title'), row.get('event'), row.get('summary'))
    brief = clauses(NUMBERING.sub('', summary))
    one_line = shortened(brief[0], 100) if brief and has_chinese(brief[0]) else ''
    if len(one_line) < 14 or one_line.rstrip('…') in headline or headline.rstrip('…') in one_line:
        one_line = ''
    return {'headline': headline, 'brief': one_line,
            'source_label': clean_source(row.get('source'), row.get('url')),
            'source_url': attribution_url(row.get('source')),
            'topic_label': TOPIC_LABELS.get(row.get('topic'), row.get('topic') or ''),
            'title_lang': 'zh' if has_chinese(headline) else 'original'}


def display_news(row):
    # Never expose the full workbook / source payload to list and report consumers.
    raw = json.loads(row.pop('_metadata', '{}'))
    parts = urlsplit(row.get('url') or '')
    host = (parts.hostname or '').removeprefix('www.')
    path = parts.path.strip('/')
    identifier = raw.get('nct') or raw.get('doi') or raw.get('public_id') or row.get('identifier', '')
    version = raw.get('version') or row.get('version', '')
    if host == 'arxiv.org' and path.startswith('abs/'):
        identifier = 'arXiv:' + re.sub(r'v[0-9]+$', '', path[4:])
        suffix = re.search(r'v[0-9]+$', path)
        version = version or ('预印本 ' + suffix.group() if suffix else '预印本')
    elif host == 'clinicaltrials.gov' and path.startswith('study/'):
        identifier = path.split('/')[1]
        version = version or ('登记更新 ' + (row.get('event_day') or '')).strip()
        if row.get('tier') == '监管原文':
            row['tier'] = '试验登记'
    elif host == 'doi.org':
        identifier = path
    if not version and row.get('tier') == '论文预印本':
        version = '预印本'
    if not version and raw.get('index') == 'Europe PMC':
        version = '文献记录'
    return {**row, **presentation(row), 'identifier': str(identifier), 'version': version,
            'version_history': raw.get('version_history', row.get('version_history', [])),
            'matched_words': raw.get('matched_words', row.get('matched_words', [])),
            'channel_names': raw.get('channel_names', row.get('channel_names', []))}


def searchable_text(row):
    display = presentation(row)
    keys = ('title', 'event', 'source', 'topic', 'summary', 'impact', 'insight')
    values = [str(row.get(key) or '') for key in keys]
    return '\n'.join([*values, display['headline'], display['source_label'], display['topic_label']])
