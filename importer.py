from collections import Counter, defaultdict
from datetime import date, datetime
import hashlib
from pathlib import Path
import re

from events import refresh_groups
from store import CHINA, json_text, prepare_news, safe_url, stable_id, stamp, upsert_news


SHEETS = ('行业资讯条目', '术语图谱', '领域术语', '信源清单', '周度小结')
URL_IN_CELL = re.compile(r'https?://[^\s，、；。）》」】<>]+', re.I)


def value(row, key):
    return str(row.get(key) if row.get(key) is not None else '').strip()


def sheet_rows(sheet):
    cells = sheet.iter_rows()
    names = [str(cell.value or '').strip() for cell in next(cells, ())]
    for index, row in enumerate(cells, 2):
        fields = {name: cell.value for name, cell in zip(names, row) if name}
        if not any(v is not None and v != '' for v in fields.values()):
            continue
        fields.update({'工作表': sheet.title, '导出行': index})
        for name, cell in zip(names, row):
            link = getattr(cell.hyperlink, 'target', None)
            if link:
                fields[f'{name}__url'] = link
        yield fields


def xlsx_timestamp(raw):
    if isinstance(raw, datetime):
        parsed = raw
    elif isinstance(raw, date):
        parsed = datetime.combine(raw, datetime.min.time())
    else:
        try:
            parsed = datetime.fromisoformat(str(raw))
        except ValueError:
            return None
    return (parsed.replace(tzinfo=CHINA) if parsed.tzinfo is None else parsed.astimezone(CHINA)).isoformat()


def xlsx_day(raw):
    ts = xlsx_timestamp(raw)
    return ts[:10] if ts else None


def cell_urls(row, column):
    values = [value(row, f'{column}__url'), value(row, column)]
    urls = (safe_url(match.rstrip('.,;)]')) for text in values for match in URL_IN_CELL.findall(text))
    return list(dict.fromkeys(url for url in urls if url))


def checked(raw):
    return int(str(raw).strip().lower() in ('true', '1', '是', '已勾选', '勾选', '✓', 'yes'))


def lookup_pairs(text, index, diagnostics, field):
    # Excel joins link labels with commas. Some of the labels contain commas themselves.
    parts = str(text).split(',') if text else []
    position = 0
    while position < len(parts):
        for stop in range(len(parts), position, -1):
            label = ','.join(parts[position:stop]).strip()
            if label in index:
                ids = index[label]
                if len(ids) == 1:
                    yield next(iter(ids))
                else:
                    diagnostics[f'{field} · 重名'] += 1
                position = stop
                break
        else:
            if parts[position].strip():
                diagnostics[f'{field} · 未匹配'] += 1
            position += 1


def load_workbook_snapshot(library, path, *, force=False):
    from openpyxl import load_workbook

    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with library.connect() as db:
        previous = library.setting(db, 'workbook_import', {})
        if previous.get('sha256') == digest and not force:
            return previous

    book = load_workbook(path, data_only=True)
    try:
        tables = {name: list(sheet_rows(book[name])) for name in SHEETS if name in book.sheetnames}
    finally:
        book.close()
    if '行业资讯条目' not in tables or not tables['行业资讯条目']:
        raise ValueError('工作簿至少需要包含非空的「行业资讯条目」工作表。')

    terms = {'domain': [], 'skill': []}
    term_index = {layer: defaultdict(set) for layer in terms}
    news_index = defaultdict(set)
    diagnostics = Counter()
    fingerprints = Counter(value(row, '事件指纹') for row in tables['行业资讯条目'])
    imported_ids = set()
    with library.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for name, layer, group, alias, desc, scene in (
                ('术语图谱', 'skill', '所属类别', '英文全称', '通俗解释', '使用场景'),
                ('领域术语', 'domain', '领域', '英文对应', '一句话解释', '典型场景')):
            for row in tables.get(name, []):
                label, english, category = value(row, '中文名称'), value(row, alias), value(row, group)
                if not label:
                    continue
                seeded = db.execute("SELECT id FROM terms WHERE id LIKE 'seed-%' AND name=? AND layer=? LIMIT 1",
                                    (label,layer)).fetchone()
                identifier = seeded['id'] if seeded else stable_id(layer, label, english, category)
                terms[layer].append((identifier, row))
                term_index[layer][label].add(identifier)
                db.execute('''INSERT INTO terms VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                           description=excluded.description,scenario=excluded.scenario,raw=excluded.raw
                           WHERE NOT EXISTS (SELECT 1 FROM term_preferences WHERE term_id=terms.id AND edited=1)''',
                           (identifier, label, ' / '.join(filter(None, (english, value(row, '缩写')))),
                            layer, category, value(row, desc), value(row, scene), json_text(row)))

        for source in tables.get('信源清单', []):
            name = value(source, '信源名称')
            urls = cell_urls(source, '主页URL')
            db.execute('''INSERT INTO sources VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                url=excluded.url,source_type=excluded.source_type,tier=excluded.tier,coverage=excluded.coverage,
                state=excluded.state,notes=excluded.notes''',
                       (stable_id('source', name), name, next(iter(urls), None), value(source, '信源类型'),
                        value(source, '信源分层'), value(source, '覆盖领域'), value(source, '状态'), value(source, '备注')))

        edition = []
        occurrences = Counter()
        for raw in tables['行业资讯条目']:
            event, summary = value(raw, '事件'), value(raw, '为什么重要')
            event_day, added_day = xlsx_day(raw.get('发生日期')), xlsx_day(raw.get('添加日期'))
            fetched_at = xlsx_timestamp(raw.get('抓取时间'))
            added_day = added_day or (fetched_at[:10] if fetched_at else None)
            source, fingerprint = value(raw, '来源'), value(raw, '事件指纹')
            title = event
            if not event or len(event) <= 20 or (';' in event and len(event) < 47):
                title = summary or event
            title = title or '未命名资讯'
            identity = (fingerprint,) if fingerprint and fingerprints[fingerprint] == 1 else (
                fingerprint, event, event_day, source, summary)
            occurrences[identity] += 1
            identifier = stable_id('xlsx', *identity, occurrences[identity])
            imported_ids.add(identifier)
            urls = cell_urls(raw, '原文链接')
            tier, source_type = value(raw, '信源分层'), value(raw, '信源类型')
            evidence = '历史摘要' if urls else '历史记录 · 缺原文链接'
            if urls and (tier == '论文预印本' or source_type in ('预印本平台', '期刊会议')):
                evidence = '仅摘要 / DOI'
            record = prepare_news(id=identifier, title=title, event=event, event_day=event_day,
                                  added_day=added_day, fetched_at=fetched_at, source=source,
                                  tier=tier, topic=value(raw, '所属主题'),
                                  verification=value(raw, '核实状态') or '待核实', url=next(iter(urls), None),
                                  fingerprint=fingerprint, evidence=evidence, summary=summary,
                                  impact=value(raw, '对行业的影响'), insight=value(raw, '对我的工作的启发'),
                                  publish_status=value(raw, '发布状态') or '未处理', draft=value(raw, '发布文案'),
                                  social=value(raw, '社交话题点'), origin='飞书 Excel', raw=raw)
            upsert_news(db, record)
            for url in urls[1:]:
                db.execute('INSERT OR IGNORE INTO evidence_links VALUES (?,?,?)', (identifier, url, source))
            db.execute('INSERT OR IGNORE INTO annotations VALUES (?,?,?,?,?)',
                       (identifier, checked(raw.get('我的收藏')), value(raw, '我的笔记心得'),
                        checked(raw.get('是否值得继续研究')), xlsx_day(raw.get('后续跟踪时间'))))
            for label in (event, summary, record['impact'], record['insight']):
                if label:
                    news_index[label].add(identifier)
            edition.append((identifier, raw))

        linked = set()
        edges = set()
        for identifier, raw in edition:
            for field, layer in (('关联术语', 'skill'), ('关联领域概念', 'domain')):
                for term_id in lookup_pairs(value(raw, field), term_index[layer], diagnostics, field):
                    linked.add((identifier, term_id))
        for layer, items in terms.items():
            other, field = ('domain', '对应领域概念') if layer == 'skill' else ('skill', '相关工程能力')
            for identifier, raw in items:
                for term_id in lookup_pairs(value(raw, field), term_index[other], diagnostics, field):
                    edges.add((term_id, identifier) if layer == 'skill' else (identifier, term_id))
                for news_id in lookup_pairs(value(raw, '关联资讯'), news_index, diagnostics, '关联资讯'):
                    linked.add((news_id, identifier))
        db.executemany('INSERT OR IGNORE INTO news_terms VALUES (?,?)', sorted(linked))
        db.executemany('INSERT OR IGNORE INTO term_edges VALUES (?,?)', sorted(edges))

        for row in tables.get('周度小结', []):
            db.execute('INSERT OR REPLACE INTO weekly_import VALUES (?,?)',
                       (stable_id('week', value(row, '周期'), value(row, '统计区间')), json_text(row)))
        summary = {'file': path.name, 'sha256': digest, 'imported_at': stamp(),
                   'tables': {name: len(rows) for name, rows in tables.items()},
                   'news': len(imported_ids), 'term_edges': len(edges), 'news_edges': len(linked),
                   'unresolved': dict(diagnostics)}
        library.set_setting(db, 'workbook_import', summary)
        if library.setting(db, 'graph_catalog'):
            library.rebuild_graph(db)
        refresh_groups(db)
        return summary
