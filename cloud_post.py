# -*- coding: utf-8 -*-
"""GitHub Actions 에서 실행됩니다. posts/*/post.json 중 올릴 시각이 된 것을 인스타그램(사진 5장)과 쓰레드(글)에 올립니다."""
import os, sys, json, time, glob, urllib.request, urllib.parse, urllib.error

IG_VER = 'v22.0'
MAX_WAIT = 55 * 60        # 올릴 시각까지 이 시간 안이면 기다렸다가 올림
MAX_LATE = 20 * 3600      # 이 시간 넘게 늦은 소식은 올리지 않음


def http(method, url, params=None, timeout=90):
    data = urllib.parse.urlencode(params).encode() if params else None
    if method == 'GET' and params:
        url += '?' + urllib.parse.urlencode(params); data = None
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP %s %s' % (e.code, e.read().decode('utf-8', 'replace')[:300]))


def threads(method, path, params):
    last = None
    for host in ('https://graph.threads.net', 'https://graph.threads.com'):
        try:
            return http(method, host + path, params)
        except RuntimeError as e:
            last = e
            if 'HTTP 4' in str(e): break
        except Exception as e:
            last = e
    raise last


def post_threads(p, uid, tok, text=None, reply_to=None, link=None):
    d = {'media_type': 'TEXT', 'text': (text if text is not None else p['threads_text'])[:500], 'access_token': tok}
    if reply_to: d['reply_to_id'] = reply_to
    lk = link if text is not None else p.get('threads_link')
    if lk: d['link_attachment'] = lk
    cid = threads('POST', '/v1.0/%s/threads' % uid, d)['id']
    last = None
    for w in (3, 8, 20):
        time.sleep(w)
        try:
            return threads('POST', '/v1.0/%s/threads_publish' % uid, {'creation_id': cid, 'access_token': tok})['id']
        except Exception as e:
            last = e
    raise last


def ig(method, path, params):
    host = 'graph.facebook.com' if os.environ.get('IG_HOST') == 'facebook' else 'graph.instagram.com'
    return http(method, 'https://%s/%s%s' % (host, IG_VER, path), params)


def wait_ready(cid, tok, tries=30):
    for _ in range(tries):
        try:
            s = ig('GET', '/' + cid, {'fields': 'status_code', 'access_token': tok}).get('status_code')
        except Exception:
            s = None
        if s == 'FINISHED': return
        if s in ('ERROR', 'EXPIRED'): raise RuntimeError('인스타 처리 실패: ' + s)
        time.sleep(4)


def post_instagram(p, uid, tok):
    kids = []
    for u in p['images'][:10]:
        r = ig('POST', '/%s/media' % uid, {'image_url': u, 'is_carousel_item': 'true', 'access_token': tok})
        kids.append(r['id'])
    for k in kids: wait_ready(k, tok)
    c = ig('POST', '/%s/media' % uid, {'media_type': 'CAROUSEL', 'children': ','.join(kids),
                                         'caption': p['ig_caption'][:2200], 'access_token': tok})['id']
    wait_ready(c, tok)
    return ig('POST', '/%s/media_publish' % uid, {'creation_id': c, 'access_token': tok})['id']


def reel_publish(cid, tok):
    wait_ready(cid, tok, 90)
    return ig('POST', '/%s/media_publish' % UID[0], {'creation_id': cid, 'access_token': tok})['id']


UID = ['']


def post_reel(p, uid, tok):
    UID[0] = uid
    cap = p['ig_caption'][:2200]
    try:
        c = ig('POST', '/%s/media' % uid, {'media_type': 'REELS', 'video_url': p['reel'], 'caption': cap,
                                           'share_to_feed': 'true', 'access_token': tok})['id']
        return reel_publish(c, tok)
    except Exception as e:
        print('  릴스 주소 방식 실패, 직접 올리기로 다시 시도:', str(e)[:200])
    data = urllib.request.urlopen(p['reel'], timeout=180).read()
    r = ig('POST', '/%s/media' % uid, {'media_type': 'REELS', 'upload_type': 'resumable', 'caption': cap,
                                       'share_to_feed': 'true', 'access_token': tok})
    req = urllib.request.Request(r.get('uri') or 'https://rupload.facebook.com/ig-api-upload/%s/%s' % (IG_VER, r['id']),
                                 data=data, method='POST',
                                 headers={'Authorization': 'OAuth ' + tok, 'offset': '0', 'file_size': str(len(data))})
    urllib.request.urlopen(req, timeout=300).read()
    return reel_publish(r['id'], tok)


def main():
    th_tok, th_id = os.environ.get('THREADS_TOKEN', ''), os.environ.get('THREADS_USER_ID', '')
    ig_tok, ig_id = os.environ.get('IG_TOKEN', ''), os.environ.get('IG_USER_ID', '')
    items = []
    for f in sorted(glob.glob('posts/*/post.json')):
        d = os.path.dirname(f)
        p = json.load(open(f, encoding='utf-8'))
        dn = os.path.join(d, 'done.json')
        done = json.load(open(dn, encoding='utf-8')) if os.path.isfile(dn) else {}
        need = (['threads'] if th_tok else []) + (['threads_reply'] if th_tok and p.get('threads_reply') else []) + (['instagram'] if ig_tok else []) + (['instagram_reel'] if ig_tok and p.get('reel') else [])
        if all(k in done for k in need): continue
        items.append((p['publish_at'], d, p, done, dn))
    items.sort(key=lambda x: x[0])
    if not items:
        print('올릴 것이 없습니다.'); return 0
    fail = 0
    for at, d, p, done, dn in items:
        now = time.time()
        if now - at > MAX_LATE:
            print('너무 늦어서 건너뜀:', d); continue
        if at - now > MAX_WAIT:
            print('아직 이름:', d, '(%d분 뒤)' % ((at - now) // 60)); continue
        if at > now:
            print('기다리는 중:', d, '%d초' % (at - now)); sys.stdout.flush(); time.sleep(at - now)
        for name, tok, uid, fn in (('threads', th_tok, th_id, post_threads), ('instagram', ig_tok, ig_id, post_instagram), ('instagram_reel', ig_tok, ig_id, post_reel)):
            if not tok or name in done: continue
            if name == 'instagram_reel' and not p.get('reel'): continue
            try:
                done[name] = fn(p, uid, tok)
                print('올림:', d, name)
            except Exception as e:
                fail += 1; print('실패:', d, name, str(e)[:300])
            json.dump(done, open(dn, 'w', encoding='utf-8'))
        if th_tok and p.get('threads_reply') and 'threads' in done and 'threads_reply' not in done:
            try:
                time.sleep(5)
                done['threads_reply'] = post_threads(p, th_id, th_tok, text=p['threads_reply'], reply_to=done['threads'])
                print('올림:', d, 'threads_reply')
            except Exception as e:
                fail += 1; print('실패:', d, 'threads_reply', str(e)[:300])
            json.dump(done, open(dn, 'w', encoding='utf-8'))
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
