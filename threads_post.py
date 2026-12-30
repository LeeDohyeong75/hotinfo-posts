# -*- coding: utf-8 -*-
"""쓰레드에 글을 올립니다. output 폴더의 쓰레드_글.txt 를 읽어 올리고, 올린 폴더에는 threads.json 표시를 남겨 중복을 막습니다."""
import sys, json, time, glob
from pathlib import Path
import threads_auth as T

HERE = Path(__file__).resolve().parent
OUT = HERE / 'output'


def token():
    if not T.TOKEN.is_file():
        print('쓰레드가 아직 연결되지 않았습니다. threads_login.bat 을 먼저 실행하세요.'); return None
    d = json.loads(T.TOKEN.read_text(encoding='utf-8'))
    left = d.get('expires_at', 0) - time.time()
    if left < 20 * 24 * 3600:        # 만료 20일 전부터 자동 갱신
        try:
            r = T.call('GET', '/refresh_access_token', params={'grant_type': 'th_refresh_token', 'access_token': d['access_token']})
            d['access_token'] = r['access_token']; d['expires_at'] = int(time.time()) + int(r.get('expires_in', 5184000))
            T.TOKEN.write_text(json.dumps(d), encoding='utf-8')
            print('(쓰레드 연결을 60일 더 연장했습니다)')
        except Exception as e:
            if left <= 0:
                print('쓰레드 연결이 만료되었습니다. threads_login.bat 을 다시 실행하세요.', str(e)[:80]); return None
    return d


def post_one(d, text, link=None):
    data = {'media_type': 'TEXT', 'text': text, 'access_token': d['access_token']}
    if link: data['link_attachment'] = link
    c = T.call('POST', '/v1.0/%s/threads' % d['user_id'], data=data)
    cid = c['id']
    last = None
    for wait in (3, 8, 20):
        time.sleep(wait)
        try:
            r = T.call('POST', '/v1.0/%s/threads_publish' % d['user_id'], data={'creation_id': cid, 'access_token': d['access_token']})
            return r['id']
        except Exception as e:
            last = e
    raise last


def folders():
    res = []
    for p in sorted(OUT.glob('*')):
        if (p / '쓰레드_글.txt').is_file() and not (p / 'threads.json').exists():
            res.append(p)
    return res


def main():
    d = token()
    if not d: return 1
    today = time.strftime('%Y%m%d')
    fl = [p for p in folders() if p.name.startswith(today) and '_auto' in p.name] if '--all' not in sys.argv else folders()
    if not fl:
        print('올릴 새 쓰레드 글이 없습니다.'); return 0
    print('쓰레드에 올릴 글:')
    for p in fl:
        t = (p / '쓰레드_글.txt').read_text(encoding='utf-8').strip().splitlines()[0]
        print(' -', p.name, '|', t[:50])
    if '--yes' not in sys.argv:
        if input('\n위 글을 쓰레드(@%s)에 지금 올릴까요? (y 입력 후 엔터): ' % d.get('username')).strip().lower() != 'y':
            print('올리지 않았습니다.'); return 0
    for i, p in enumerate(fl):
        text = (p / '쓰레드_글.txt').read_text(encoding='utf-8').strip()
        lf = p / '쓰레드_링크.txt'
        link = lf.read_text(encoding='utf-8').strip() if lf.is_file() else None
        try:
            pid = post_one(d, text[:500], link)
            (p / 'threads.json').write_text(json.dumps({'id': pid, 'at': time.strftime('%Y-%m-%d %H:%M')}), encoding='utf-8')
            print('올림:', p.name)
        except Exception as e:
            print('실패:', p.name, str(e)[:160])
        if i < len(fl) - 1: time.sleep(5)
    return 0


if __name__ == '__main__':
    sys.exit(main())
