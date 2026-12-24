"""Starter vocabulary and editable term links for the local graph."""

from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

from editorial import has_chinese


CATALOG_BYTES = Path(__file__).with_name('graph_terms.json').read_bytes()
CATALOG = json.loads(CATALOG_BYTES)
VERSION = '1-' + sha256(CATALOG_BYTES).hexdigest()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS term_preferences (
    term_id TEXT PRIMARY KEY REFERENCES terms ON DELETE CASCADE,
    auto INTEGER NOT NULL CHECK(auto IN (0,1)), edited INTEGER NOT NULL CHECK(edited IN (0,1))
);
CREATE TABLE IF NOT EXISTS auto_news_terms (
    news_id TEXT REFERENCES news ON DELETE CASCADE, term_id TEXT REFERENCES terms ON DELETE CASCADE,
    PRIMARY KEY(news_id,term_id)
);
CREATE INDEX IF NOT EXISTS auto_news_by_term ON auto_news_terms(term_id);
CREATE TABLE IF NOT EXISTS news_term_overrides (
    news_id TEXT REFERENCES news ON DELETE CASCADE, term_id TEXT REFERENCES terms ON DELETE CASCADE,
    linked INTEGER NOT NULL CHECK(linked IN (0,1)), PRIMARY KEY(news_id,term_id)
);
CREATE INDEX IF NOT EXISTS news_overrides_by_term ON news_term_overrides(term_id);
CREATE VIEW IF NOT EXISTS effective_news_terms AS
    SELECT n.news_id,n.term_id FROM news_terms n
    WHERE NOT EXISTS (SELECT 1 FROM news_term_overrides o WHERE o.news_id=n.news_id AND o.term_id=n.term_id)
    UNION ALL
    SELECT a.news_id,a.term_id FROM auto_news_terms a
    WHERE NOT EXISTS (SELECT 1 FROM news_terms n WHERE n.news_id=a.news_id AND n.term_id=a.term_id)
      AND NOT EXISTS (SELECT 1 FROM news_term_overrides o WHERE o.news_id=a.news_id AND o.term_id=a.term_id)
    UNION ALL
    SELECT o.news_id,o.term_id FROM news_term_overrides o WHERE o.linked=1;
'''


def normalized(s):
    return unicodedata.normalize('NFKC', s).strip().casefold()


def aliases(value):
    return [part.strip() for part in re.split(r'\s+/\s+|[\n,，、]', value) if part.strip()]


def install_starter_terms(db):
    existing = {}
    for row in db.execute('SELECT id,name,layer FROM terms ORDER BY id'):
        existing.setdefault((normalized(row['name']), row['layer']), row['id'])
    ids = {}
    for key, name, alias, layer, category, definition in CATALOG['terms']:
        candidate = existing.get((normalized(name), layer), 'seed-' + key)
        ids[key] = candidate
        db.execute('INSERT OR IGNORE INTO terms VALUES (?,?,?,?,?,?,?,?)',
                   (candidate,name,alias,layer,category,definition,'','{"origin":"内置术语"}'))
        db.execute('INSERT OR IGNORE INTO term_preferences VALUES (?,1,0)', (candidate,))
    db.executemany('INSERT OR IGNORE INTO term_edges VALUES (?,?)',
                   ((ids[a],ids[b]) for a,b in CATALOG['edges']))


def matcher(name, alias):
    words = {normalized(w) for w in [name, *aliases(alias)] if len(normalized(w)) >= 3}
    patterns = [re.escape(w) if has_chinese(w) else r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])'
                for w in sorted(words, key=lambda x: (-len(x),x))]
    return re.compile('|'.join(patterns)) if patterns else None


def refresh_auto_links(db, *, news_ids=None, term_id=None):
    if term_id:
        db.execute('DELETE FROM auto_news_terms WHERE term_id=?', (term_id,))
    elif news_ids is None:
        db.execute('DELETE FROM auto_news_terms')
    else:
        db.executemany('DELETE FROM auto_news_terms WHERE news_id=?', ((x,) for x in news_ids))
    rows = db.execute('''SELECT t.id,t.name,t.alias FROM terms t LEFT JOIN term_preferences p ON p.term_id=t.id
                         WHERE COALESCE(p.auto,t.layer='domain')=1 AND (? IS NULL OR t.id=?)
                         ORDER BY t.id''', (term_id,term_id))
    rules = [(row['id'], rule) for row in rows if (rule := matcher(row['name'],row['alias']))]
    matched = []
    for row in db.execute('SELECT id,title,event,summary FROM news'):
        if news_ids is not None and row['id'] not in news_ids:
            continue
        title = normalized(f'{row["title"]}\n{row["event"]}')
        summary = normalized(row['summary'])
        matched.extend((row['id'], key) for key, rule in rules if rule.search(title) or rule.search(summary))
    db.executemany('INSERT OR IGNORE INTO auto_news_terms VALUES (?,?)', matched)
    return len(matched)


def term_fields(data):
    limits = {'name': 100, 'alias': 500, 'category': 80, 'description': 1200, 'scenario': 800}
    fields = {}
    for field, limit in limits.items():
        value = data.get(field, '')
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError('术语字段内容或长度无效。')
        fields[field] = value.strip()
    if not fields['name'] or not fields['category']:
        raise ValueError('请输入术语名称和领域。')
    fields['alias'] = ' / '.join(dict.fromkeys(aliases(fields['alias'])))
    return fields
