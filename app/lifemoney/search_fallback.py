"""Pilot 21 P3: bounded free fallback for official-source link DISCOVERY.

No paid APIs, no publication, no evidence fetching, no policy bypass. An
untrusted search listing only becomes a proposed source after the existing
official-HTTPS/title gates. Fail closed when HTML layout changes or blocked.
"""
from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, ProxyHandler, build_opener

_MAX_BYTES = 300_000
_MAX_REQUESTS = 3
_MAX_ITEMS_PER_REQUEST = 15


class _ResultParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self._active = None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._active is not None:
            self._depth += 1
            return
        if tag == 'a' and 'result__a' in str(attrs.get('class', '')).split():
            self._active = {'href': attrs.get('href', ''), 'text': []}
            self._depth = 1

    def handle_data(self, data):
        if self._active is not None:
            self._active['text'].append(data)

    def handle_endtag(self, tag):
        if self._active is None:
            return
        self._depth -= 1
        if self._depth <= 0:
            self.results.append(self._active)
            self._active = None
            self._depth = 0


def _target_link(href):
    """Decode only known DDG outbound wrappers. Do not follow redirects."""
    href = str(href).strip()
    if not href:
        return ''
    p = urlsplit(href)
    if p.hostname and p.hostname.lower() in ('duckduckgo.com', 'www.duckduckgo.com'):
        if p.path.rstrip('/') != '/l':
            return ''
        href = parse_qs(p.query).get('uddg', [''])[0]
        p = urlsplit(href)
    elif p.path.rstrip('/') == '/l' and not p.hostname:
        href = parse_qs(p.query).get('uddg', [''])[0]
        p = urlsplit(href)
    # Provider-linked search results are just pointers; final official-domain
    # validation happens through existing assess_response and rank_results.
    if p.scheme.lower() != 'https' or not p.hostname or p.username or p.password:
        return ''
    return href


def parse_ddg_results(blob):
    if isinstance(blob, bytes):
        html = blob.decode('utf-8-sig', errors='replace')
    elif isinstance(blob, str):
        html = blob
    else:
        raise TypeError('HTML response must be bytes or str')
    parser = _ResultParser()
    parser.feed(html)
    result = []
    for item in parser.results:
        url = _target_link(item['href'])
        title = ' '.join(''.join(item['text']).split())[:160]
        if url and title:
            result.append({'url': url, 'title': title,
                           'method': 'SEARCH_LINK_ONLY_NOT_VERIFIED'})
        if len(result) >= _MAX_ITEMS_PER_REQUEST:
            break
    return result


def _fetch_html(endpoint):
    from .fact_verification import _NoRedirect
    client = build_opener(ProxyHandler(), _NoRedirect())
    req = Request(endpoint, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml;q=0.8',
        'Accept-Language': 'ko-KR,ko;q=0.9,en;q=0.6',
    })
    with client.open(req, timeout=9) as response:
        content_type = response.headers.get_content_type()
        if content_type not in ('text/html', 'application/xhtml+xml'):
            raise ValueError('Search provider returned a non-HTML response')
        blob = response.read(_MAX_BYTES + 1)
        if len(blob) > _MAX_BYTES:
            raise ValueError('Search provider response was too large')
        return blob


def search_ddg_html(topic, plan, *, reader=None, request_id_start=1):
    """Try at most 3 issuer-scoped no-JS queries; always preserve audit records.

    The optional reader(endpoint) is for fully offline automated tests only.
    Only result titles/URLs are read; original documents are NOT fetched.
    """
    from .search_response import assess_response

    rows = []
    records = []
    errors = []
    seen = set()
    for phrase, domain in list(plan)[:_MAX_REQUESTS]:
        query = f'{phrase} {domain}'.strip()
        if not query or query in seen:
            continue
        seen.add(query)
        request_id = request_id_start + len(records)
        endpoint = 'https://html.duckduckgo.com/html/?' + urlencode({'q': query})
        record = {
            'engine': 'DuckDuckGo HTML', 'attempt_kind': 'alternate_official_site',
            'request_id': request_id, 'query': query, 'endpoint': endpoint,
            'status': 'FAILED', 'http_status': None,
            'transport_success': False, 'parse_success': False,
            'raw_item_count': 0, 'returned_url_count': 0,
            'reader': 'TEST_FIXTURE' if reader is not None else 'LIVE_HTTP',
        }
        current = []
        try:
            blob = (reader(endpoint) if reader is not None else _fetch_html(endpoint))
            record['transport_success'] = True
            if len(blob) > _MAX_BYTES:
                raise ValueError('Search provider response was too large')
            record['response_bytes'] = len(blob)
            current = parse_ddg_results(blob)
            record['parse_success'] = True
            record['status'] = 'SUCCESS'
            record['raw_item_count'] = len(current)
            record['returned_url_count'] = len(current)
            for idx, row in enumerate(current, 1):
                row.update(engine='DuckDuckGo HTML', request_id=request_id,
                           candidate_id=f'{request_id}:{idx}')
            record.update(assess_response(topic, current))
            if not current:
                record['content_status'] = 'SEARCH_RESPONSE_EMPTY_OR_BLOCKED'
                record['content_valid'] = False
        except Exception as exc:
            record.update(content_status='SEARCH_RESPONSE_FAILED', content_valid=False,
                          topic_related_count=0, topic_unrelated_count=0,
                          official_match_count=0,
                          error_type=type(exc).__name__, error=str(exc)[:300])
            errors.append(f'{query}: {type(exc).__name__}: {str(exc)[:150]}')
        for row in current:
            row['response_content_status'] = record['content_status']
        rows.extend(current)
        records.append(record)
        if record.get('content_valid'):
            break
    return {'rows': rows, 'requests': records, 'errors': errors}
