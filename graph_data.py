"""Select a readable neighborhood from the saved term and article relations."""

from editorial import TOPIC_LABELS


def co_terms(db, identifier, direct_ids, limit):
    candidates = db.execute('''SELECT t.id,t.name,t.layer,t.category,count(*) shared
        FROM effective_news_terms anchor JOIN effective_news_terms other ON other.news_id=anchor.news_id
        JOIN terms t ON t.id=other.term_id
        WHERE anchor.term_id=? AND other.term_id<>anchor.term_id
        GROUP BY t.id ORDER BY shared DESC,t.name,t.id LIMIT ?''',
        (identifier, limit + len(direct_ids))).fetchall()
    return [dict(term) for term in candidates if term['id'] not in direct_ids][:limit]


def neighborhood(db, term, direct, articles):
    center = term['id']
    direct_ids = {item['id'] for item in direct}
    related = co_terms(db, center, direct_ids, 6 if not direct else 4)
    peers = direct[:6] + related
    terms = [term, *peers]
    items = articles[:5]
    nodes = [{'id': node['id'], 'label': node['name'], 'kind': node['layer'],
              'category': TOPIC_LABELS.get(node['category'], node['category'])} for node in terms]
    nodes.extend({'id': row['id'], 'label': row['headline'], 'kind': 'news',
                  'category': row['topic_label'], 'day': row['event_day']} for row in items)
    term_ids = tuple(node['id'] for node in terms)
    marks = ','.join('?' for _ in term_ids)
    term_edges = db.execute(f'''SELECT domain_id,skill_id FROM term_edges
        WHERE domain_id IN ({marks}) AND skill_id IN ({marks})''', (*term_ids, *term_ids))
    edges = [{'from': row['domain_id'], 'to': row['skill_id'], 'kind': 'term'} for row in term_edges]
    edges.extend({'from': center, 'to': node['id'], 'kind': 'shared', 'count': node['shared']} for node in related)
    if items:
        article_ids = tuple(row['id'] for row in items)
        article_marks = ','.join('?' for _ in article_ids)
        article_edges = db.execute(f'''SELECT term_id,news_id FROM effective_news_terms
            WHERE news_id IN ({article_marks}) AND term_id IN ({marks})''', (*article_ids, *term_ids))
        edges.extend({'from': row['term_id'], 'to': row['news_id'], 'kind': 'news'} for row in article_edges)
    return {'center': center, 'nodes': nodes, 'edges': edges}
