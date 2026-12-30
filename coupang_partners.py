# -*- coding: utf-8 -*-
"""쿠팡 파트너스 연동. (1) 파트너스 링크를 손으로 적어 두는 방식 (2) API 키가 있으면 상품 검색·링크 자동 생성.
서명 방식은 쿠팡 파트너스 Open API 의 HMAC-SHA256 입니다."""
import json, hmac, hashlib, time, urllib.request, urllib.parse, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONF = HERE / 'coupang_config.json'
HOST = 'https://api-gateway.coupang.com'
BASE = '/v2/providers/affiliate_open_api/apis/openapi'
DISCLOSURE = '이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.'
DISCLOSURE_VIDEO = '이 영상은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.'


def load_conf():
    if CONF.is_file():
        try:
            d = json.loads(CONF.read_text(encoding='utf-8'))
            if d.get('access_key') and d.get('secret_key'): return d
        except Exception:
            pass
    return None


def authorization(method, path, query, access, secret, now=None):
    """Authorization 헤더 값. 서명 대상 = 날짜 + 방식 + 경로 + 쿼리(물음표 없이)."""
    t = time.gmtime(now if now is not None else time.time())
    signed = time.strftime('%y%m%d', t) + 'T' + time.strftime('%H%M%S', t) + 'Z'
    msg = signed + method + path + query
    sig = hmac.new(secret.encode('utf-8'), msg.encode('utf-8'), hashlib.sha256).hexdigest()
    return 'CEA algorithm=HmacSHA256, access-key=%s, signed-date=%s, signature=%s' % (access, signed, sig)


def call(method, path, query_params=None, body=None, conf=None, timeout=60):
    conf = conf or load_conf()
    if not conf: raise RuntimeError('쿠팡 파트너스 API 키가 등록되어 있지 않습니다.')
    query = urllib.parse.urlencode(query_params or {}, quote_via=urllib.parse.quote)
    full = BASE + path
    headers = {'Authorization': authorization(method, full, query, conf['access_key'], conf['secret_key']),
               'Content-Type': 'application/json;charset=UTF-8'}
    url = HOST + full + ('?' + query if query else '')
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raise RuntimeError('쿠팡 응답 HTTP %s %s' % (e.code, e.read().decode('utf-8', 'replace')[:200]))
    code = str(res.get('rCode', '0'))
    if code not in ('0', '200'):
        raise RuntimeError('쿠팡 오류 %s %s' % (code, res.get('rMessage', '')))
    return res


def _items(res):
    d = res.get('data')
    if isinstance(d, dict): d = d.get('productData') or d.get('items') or []
    return d if isinstance(d, list) else []


def search(keyword, limit=5, sub_id=None):
    q = {'keyword': keyword, 'limit': str(limit)}
    if sub_id: q['subId'] = sub_id
    out = []
    for i in _items(call('GET', '/products/search', q)):
        link = i.get('productUrl') or i.get('url')
        name = i.get('productName') or i.get('title')
        if link and name:
            out.append({'name': str(name), 'url': link, 'rocket': bool(i.get('isRocket') or i.get('is_rocket'))})
    return out


def deeplink(url, sub_id=None):
    body = {'coupangUrls': [url]}
    if sub_id: body['subId'] = sub_id
    items = _items(call('POST', '/v1/deeplink', body=body))
    for i in items:
        s = i.get('shortenUrl') or i.get('landingUrl')
        if s: return s
    raise RuntimeError('쿠팡 링크를 만들지 못했습니다.')
