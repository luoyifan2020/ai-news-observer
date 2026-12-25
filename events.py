"""Conservative event groups. A link by itself can point to a digest, not an event."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit


_REVIEW = Path(__file__).with_name('event_groups.json').read_bytes()
REVIEWED_GROUPS = json.loads(_REVIEW)
GROUP_REVISION = '3-' + sha256(_REVIEW).hexdigest()

PRIMARY_HOSTS = {
    'doi.org', 'arxiv.org', 'biorxiv.org', 'medrxiv.org', 'nature.com', 'science.org', 'cell.com',
    'clinicaltrials.gov', 'legendstar.com.cn', 'blog.google', 'openai.com', 'deepmind.google', 'xtalpi.com', 'news.gov.hk',
}
PRIMARY_TIERS = {'一手发布', '监管原文', '论文预印本', '试验登记'}


def title_key(text):
    return re.sub(r'[^\w]+', '', unicodedata.normalize('NFKC', text).casefold())


def primary_link(row):
    parts = urlsplit(row['url'] or '')
    host = (parts.hostname or '').removeprefix('www.')
    path = parts.path.strip('/')
    if not path:
        return False
    if host in PRIMARY_HOSTS or host.endswith(('.gov', '.gov.cn', '.gov.uk', '.europa.eu')):
        return True
    press_release = host == 'biospace.com' and path.startswith('press-releases/')
    company_notice = host == 'stockwatch.com' and '公司公告' in row['source']
    return bool((press_release or company_notice) and row['tier'] in PRIMARY_TIERS)


def evidence_rank(row):
    direct = primary_link(row)
    verified = row['verification'] == '已核实一手'
    return int(direct) * 100 + int(verified and bool(row['url'])) * 20 + int(bool(row['url'])) * 10 + int(verified)


def refresh_groups(db):
    rows = {row['id']: row for row in db.execute('''SELECT id,title,event_day,fingerprint,
            url,source,tier,verification,raw FROM news''')}
    parents = {}

    def root(ident):
        parents.setdefault(ident, ident)
        while ident != parents[ident]:
            parents[ident] = parents[parents[ident]]
            ident = parents[ident]
        return ident

    def join(members):
        present = [ident for ident in members if ident in rows]
        if len(present) < 2:
            return
        anchor = root(present[0])
        for ident in present[1:]:
            parents[root(ident)] = anchor

    by_title, by_fingerprint = defaultdict(list), defaultdict(list)
    by_doi = defaultdict(list)
    for ident, row in rows.items():
        # Match versions across dates only on explicit identifiers. Keep each source as a separate row.
        raw = json.loads(row['raw'])
        url = urlsplit(row['url'] or '')
        doi = raw.get('published_doi') or raw.get('doi') or (
            url.path.strip('/') if url.hostname in ('doi.org', 'dx.doi.org') else '')
        if isinstance(doi, str) and re.fullmatch(r'10[.][0-9]{4,9}/[^\s]+', doi):
            by_doi[doi.casefold()].append(ident)
        if not row['event_day']:
            continue
        if row['tier'] == '试验登记':
            # Different registrations can use an identical public study title.
            continue
        key = title_key(row['title'])
        if len(key) >= 20:
            by_title[(row['event_day'], key)].append(ident)
        if row['fingerprint']:
            by_fingerprint[(row['event_day'], row['fingerprint'])].append(ident)
    for pool in (by_title, by_fingerprint, by_doi, REVIEWED_GROUPS):
        for members in pool.values():
            join(members)

    groups = defaultdict(list)
    for ident in parents:
        groups[root(ident)].append(ident)
    db.execute('DELETE FROM event_members')
    db.executemany('INSERT INTO event_members VALUES (?,?,?,?,?)', (
        (ident, min(members), len(members), evidence_rank(rows[ident]), int(primary_link(rows[ident])))
        for members in groups.values() for ident in members))
