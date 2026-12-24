"""Read public RSS and Atom using the Python standard library."""

from datetime import datetime
from email.utils import parsedate_to_datetime
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as XML

from editorial import plain
from store import CHINA, safe_url


URL_LIMIT = 4_000_000


def public_url(url):
    valid = safe_url(url)
    if not valid:
        raise ValueError('RSS 需要有效的公开 HTTP(S) 地址。')
    parsed = urlsplit(valid)
    host = parsed.hostname
    if not host or '.' not in host and ':' not in host or host.rstrip('.').endswith(('.local', '.localhost')):
        raise ValueError('RSS 需要公开站点。')
    addresses = {ipaddress.ip_address(row[4][0].split('%')[0]) for row in socket.getaddrinfo(
        host, parsed.port or (443 if parsed.scheme == 'https' else 80), type=socket.SOCK_STREAM)}
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise ValueError('RSS 地址不能指向本机或内网。')
    return valid


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public_url(newurl))


def value_date(value):
    if not value:
        return None
    for parser in (lambda x: datetime.fromisoformat(x.replace('Z', '+00:00')), parsedate_to_datetime):
        try:
            result = parser(value.strip())
            return (result.astimezone(CHINA) if result.tzinfo else result).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            continue
    return None


def text_of(node, names):
    for child in node:
        if child.tag.rsplit('}', 1)[-1] in names:
            value = ' '.join(child.itertext()).strip()
            if value:
                return value
    return ''


def parse_feed(data, url):
    # External declarations are unnecessary for RSS and Atom.
    if b'<!DOCTYPE' in data.replace(b'\x00', b'').upper():
        raise ValueError('订阅包含不支持的 XML 文档类型。')
    root = XML.fromstring(data)
    kind = root.tag.rsplit('}', 1)[-1].lower()
    if kind not in ('feed', 'rss', 'rdf'):
        raise ValueError('返回内容不是 RSS 或 Atom。请填写订阅地址，而非网页地址。')
    atom = kind == 'feed'
    channel = root.find('{*}channel')
    nodes = root.findall('{*}entry') if atom else root.findall('.//{*}item')
    rows = []
    for item in nodes:
        if atom:
            url_value = next((link.get('href', '') for link in item.findall('{*}link')
                              if link.get('rel', 'alternate') == 'alternate' and link.get('href')), '')
        else:
            url_value = text_of(item, {'link'})
        title = plain(text_of(item, {'title'}))[:500]
        link = safe_url(urljoin(url, url_value)) if url_value else None
        if not title or not link:
            continue
        date = value_date(text_of(item, {'published'})) or value_date(text_of(item, {'pubDate','date','updated'}))
        summary = plain(text_of(item, {'description','summary','content','encoded'}))[:1500]
        publisher = item.find('{*}source')
        rows.append({'title': title, 'url': link, 'event_day': date, 'summary': summary,
                     'publisher': (publisher.text or '').strip() if publisher is not None else '',
                     'publisher_url': safe_url(publisher.get('url')) if publisher is not None else None})
    return {'title':plain(text_of(channel if channel is not None else root, {'title'})), 'items':rows}


def read_feed(url):
    request = Request(public_url(url), headers={
        'User-Agent':'LocalAINews/1.0 (public feed reader)',
        'Accept':'application/rss+xml, application/atom+xml, application/xml, text/xml',
    })
    with build_opener(PublicRedirect()).open(request, timeout=14) as response:
        data = response.read(URL_LIMIT+1)
        url = response.geturl()
    if len(data) > URL_LIMIT:
        raise ValueError('订阅响应超过 4 MB。')
    return parse_feed(data, url)
