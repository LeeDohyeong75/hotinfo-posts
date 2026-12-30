# -*- coding: utf-8 -*-
"""오늘 만든 카드·글을 GitHub 보관함에 올려 두면, 정해진 시각에 GitHub 가 인스타그램·쓰레드에 대신 올려 줍니다. (노트북이 꺼져 있어도 됩니다)"""
import sys, json, time, base64, hashlib, io, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime, timedelta, timezone

HERE = Path(__file__).resolve().parent
OUT = HERE / 'output'
KST = timezone(timedelta(hours=9))
CONF = json.loads((HERE / 'github_config.json').read_text(encoding='utf-8')) if (HERE / 'github_config.json').is_file() else None
import os
ACTIONS = os.environ.get('GITHUB_ACTIONS') == 'true' and bool(os.environ.get('GH_TOKEN'))   # GitHub 서버에서 자동 실행 중
if ACTIONS and '/' in os.environ.get('GITHUB_REPOSITORY', ''):
    _o, _r = os.environ['GITHUB_REPOSITORY'].split('/', 1)
    CONF = {'token': os.environ['GH_TOKEN'], 'user': _o, 'repo': _r, 'branch': os.environ.get('GITHUB_REF_NAME') or 'main'}

WORKFLOW = """name: post
on:
  schedule:
    - cron: '0 22 * * *'
    - cron: '45 2 * * *'
    - cron: '45 8 * * *'
  workflow_dispatch:
permissions:
  contents: write
concurrency:
  group: post
  cancel-in-progress: false
jobs:
  post:
    runs-on: ubuntu-latest
    timeout-minutes: 80
    steps:
      - uses: actions/checkout@v4
      - name: post
        run: python3 cloud_post.py
        env:
          THREADS_TOKEN: ${{ secrets.THREADS_TOKEN }}
          THREADS_USER_ID: ${{ secrets.THREADS_USER_ID }}
          IG_TOKEN: ${{ secrets.IG_TOKEN }}
          IG_USER_ID: ${{ secrets.IG_USER_ID }}
          IG_HOST: ${{ secrets.IG_HOST }}
      - name: save
        if: always()
        run: |
          git config user.name hotinfo-bot
          git config user.email bot@users.noreply.github.com
          git add -A posts
          git diff --cached --quiet || (git commit -q -m done && git pull --rebase -q && git push -q)
"""


def gh(method, path, body=None):
    req = urllib.request.Request('https://api.github.com' + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + CONF['token'], 'Accept': 'application/vnd.github+json',
                                          'User-Agent': 'hotinfo', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            t = r.read().decode('utf-8')
            return json.loads(t) if t else {}
    except urllib.error.HTTPError as e:
        if e.code == 404 and method == 'GET': return None
        raise RuntimeError('GitHub HTTP %s %s' % (e.code, e.read().decode('utf-8', 'replace')[:200]))


def repo(p): return '/repos/%s/%s%s' % (CONF['user'], CONF['repo'], p)


def put(path, data, msg='add'):
    cur = gh('GET', repo('/contents/' + path))
    blob = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
    if cur and cur.get('sha') == blob: return False
    body = {'message': msg, 'content': base64.b64encode(data).decode(), 'branch': CONF['branch']}
    if cur: body['sha'] = cur['sha']
    gh('PUT', repo('/contents/' + path), body); return True


def set_secret(name, value):
    from nacl import public, encoding
    k = gh('GET', repo('/actions/secrets/public-key'))
    box = public.SealedBox(public.PublicKey(k['key'].encode(), encoding.Base64Encoder()))
    enc = base64.b64encode(box.encrypt(value.encode())).decode()
    gh('PUT', repo('/actions/secrets/' + name), {'encrypted_value': enc, 'key_id': k['key_id']})


def load(name):
    f = HERE / name
    return json.loads(f.read_text(encoding='utf-8')) if f.is_file() else None


def slot_times(n):
    from yt_upload import slots
    s = slots(n)
    if any(x is None for x in s):
        day = (datetime.now(KST) - timedelta(hours=6) + timedelta(days=1)).date()
        d = []
        for t in ('07:30', '12:10', '18:10'):
            h, m = t.split(':'); d.append(datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=KST).astimezone(timezone.utc))
        s = [x or (d[i] if i < len(d) else d[-1]) for i, x in enumerate(s)]
    return s


def reels_on():
    f = HERE / '릴스.txt'
    if f.is_file():
        t = (f.read_text(encoding='utf-8-sig').strip().lower().split() or ['켜기'])[0]
        if t in ('0', '끄기', 'off', 'no', 'n'): return False
    return True


def put_media(name, data):
    """영상 파일을 'media' 가지에 올립니다. 매번 기록을 새로 시작하고 5일 지난 영상은 지워서 보관함이 커지지 않습니다."""
    ref = gh('GET', repo('/git/ref/heads/media'))
    base, old = None, []
    if ref:
        c = gh('GET', repo('/git/commits/' + ref['object']['sha']))
        base = c['tree']['sha']
        old = [e for e in gh('GET', repo('/git/trees/%s?recursive=1' % base)).get('tree', []) if e.get('type') == 'blob']
    limit = (datetime.now(KST) - timedelta(days=5)).strftime('%Y%m%d')
    tree = [{'path': e['path'], 'mode': '100644', 'type': 'blob', 'sha': None} for e in old
            if e['path'][:8].isdigit() and e['path'][:8] < limit and e['path'] != name]
    blob = gh('POST', repo('/git/blobs'), {'content': base64.b64encode(data).decode(), 'encoding': 'base64'})
    tree.append({'path': name, 'mode': '100644', 'type': 'blob', 'sha': blob['sha']})
    body = {'tree': tree}
    if base: body['base_tree'] = base
    t = gh('POST', repo('/git/trees'), body)
    c = gh('POST', repo('/git/commits'), {'message': 'media', 'tree': t['sha'], 'parents': []})
    if ref: gh('PATCH', repo('/git/refs/heads/media'), {'sha': c['sha'], 'force': True})
    else: gh('POST', repo('/git/refs'), {'ref': 'refs/heads/media', 'sha': c['sha']})
    return 'https://raw.githubusercontent.com/%s/%s/media/%s' % (CONF['user'], CONF['repo'], name)


def jpegs(folder):
    from PIL import Image
    res = []
    for p in sorted(folder.glob('카드*.png')):
        b = io.BytesIO(); Image.open(p).convert('RGB').save(b, 'JPEG', quality=92); res.append(b.getvalue())
    return res


def sync():
    put('cloud_post.py', (HERE / 'cloud_post.py').read_bytes(), 'update program')
    put('.github/workflows/post.yml', WORKFLOW.encode('utf-8'), 'update schedule')
    th = None
    if (HERE / 'threads_token.json').is_file():
        import threads_post
        th = threads_post.token()
    if th:
        set_secret('THREADS_TOKEN', th['access_token']); set_secret('THREADS_USER_ID', str(th['user_id']))
    ig = load('instagram_token.json')
    if ig:
        set_secret('IG_TOKEN', ig['access_token']); set_secret('IG_USER_ID', str(ig['user_id'])); set_secret('IG_HOST', ig.get('host', 'instagram'))
    else:
        print('(인스타그램은 아직 연결 전이라 쓰레드만 예약됩니다)')


def refresh_threads():
    """GitHub 서버에서: 쓰레드 연결(60일짜리)을 미리 연장하고, 새 값을 GitHub 비밀 저장소에 다시 넣습니다."""
    raw = os.environ.get('THREADS_JSON', '').strip()
    if not raw:
        print('쓰레드 연결 정보가 없어 건너뜁니다.'); return 0
    (HERE / 'threads_token.json').write_text(raw, encoding='utf-8')
    before = json.loads(raw)
    import threads_post
    d = threads_post.token()
    if not d:
        print('실패: 쓰레드 연결이 만료되었습니다. 내 컴퓨터에서 threads_login.bat 을 실행한 뒤 클라우드_켜기.bat 을 다시 실행하세요.'); return 1
    if d.get('access_token') != before.get('access_token'):
        set_secret('THREADS_JSON', json.dumps(d)); set_secret('THREADS_TOKEN', d['access_token']); set_secret('THREADS_USER_ID', str(d['user_id']))
        print('쓰레드 연결을 연장하고 새 값을 저장했습니다.')
    else:
        print('쓰레드 연결은 아직 여유가 있습니다.')
    return 0


def retime():
    """이미 예약된 글 중 가장 이른 것 하나를 3분 뒤로 바꿔 바로 시험합니다."""
    fl = [p for p in sorted(OUT.glob('*')) if (p / 'cloud.json').is_file()]
    for p in fl:
        try: pid = json.loads((p / 'cloud.json').read_text(encoding='utf-8')).get('pid') or p.name
        except Exception: pid = p.name
        cur = gh('GET', repo('/contents/posts/%s/post.json' % pid))
        if not cur: continue
        if gh('GET', repo('/contents/posts/%s/done.json' % pid)): continue
        d = json.loads(base64.b64decode(cur['content']).decode('utf-8'))
        d['publish_at'] = int(time.time()) + 180
        put('posts/%s/post.json' % pid, json.dumps(d, ensure_ascii=False).encode('utf-8'), 'retime')
        gh('POST', repo('/actions/workflows/post.yml/dispatches'), {'ref': CONF['branch']})
        print('시험 예약:', pid, '- 3분 뒤 올라갑니다. 5~7분 뒤 쓰레드와 인스타그램을 확인하세요.')
        return 0
    print('시험할 예약 글이 없습니다.'); return 0


def main():
    if not CONF:
        print('GitHub 연결이 안 되어 있습니다. github_register.bat 을 먼저 실행하세요.'); return 1
    if '--refresh-threads' in sys.argv:
        return refresh_threads()
    if '--sync' in sys.argv:
        sync(); print('로그인 정보와 프로그램을 GitHub 에 갱신했습니다.'); return 0
    if '--retime' in sys.argv:
        sync(); return retime()
    now_mode = '--now' in sys.argv
    today = time.strftime('%Y%m%d')
    fl = [p for p in sorted(OUT.glob('*')) if p.name.startswith(today) and '_auto' in p.name
          and (p / '인스타_캡션.txt').is_file() and (p / '카드01.png').is_file() and (not (p / 'cloud.json').exists() or (p / 'cloud.json').stat().st_mtime < (p / '카드01.png').stat().st_mtime - 2)]
    if not fl:
        print('예약 올릴 새 글이 없습니다.'); return 0
    times = [datetime.now(timezone.utc) + timedelta(minutes=3 + 2 * i) for i in range(len(fl))] if now_mode else slot_times(len(fl))
    print('인스타그램(카드+릴스)·쓰레드에 올릴 예약:')
    for p, t in zip(fl, times):
        first = (p / '쓰레드_글.txt').read_text(encoding='utf-8').strip().splitlines()[0] if (p / '쓰레드_글.txt').is_file() else ''
        print(' -', p.name, '|', first[:40], '|', t.astimezone(KST).strftime('%m월 %d일 %H:%M'))
    if '--yes' not in sys.argv and input('\n위 내용을 예약할까요? (y 입력 후 엔터): ').strip().lower() != 'y':
        print('예약하지 않았습니다.'); return 0
    if not ACTIONS: sync()
    ig_ok = ACTIONS or bool(load('instagram_token.json'))
    # 3) 카드 사진과 글
    for p, t in zip(fl, times):
        pid = p.name
        if gh('GET', repo('/contents/posts/%s/done.json' % pid)):   # 같은 이름의 옛 글이 이미 올라간 경우 새 이름으로
            pid = pid + '_' + time.strftime('%H%M')
        urls = []
        for i, b in enumerate(jpegs(p), 1):
            path = 'posts/%s/card%d.jpg' % (pid, i)
            put(path, b, 'card'); urls.append('https://raw.githubusercontent.com/%s/%s/%s/%s' % (CONF['user'], CONF['repo'], CONF['branch'], path))
        reel = None
        mp4 = p / '쇼츠영상.mp4'
        if reels_on() and ig_ok and mp4.is_file():
            try:
                data = mp4.read_bytes()
                if len(data) > 90 * 1024 * 1024: raise RuntimeError('영상이 너무 큽니다(90MB 초과)')
                reel = put_media(pid + '.mp4', data)
            except Exception as e:
                print('  (릴스 영상 올리기 실패, 카드만 예약합니다: %s)' % str(e)[:150])
        rd = lambda n: (p / n).read_text(encoding='utf-8').strip() if (p / n).is_file() else ''
        post = {'publish_at': int(t.timestamp()), 'images': urls, 'ig_caption': rd('인스타_캡션.txt'),
                'threads_text': rd('쓰레드_글.txt'), 'threads_link': rd('쓰레드_링크.txt') or None,
                'threads_reply': rd('쓰레드_쿠팡.txt') or None, 'reel': reel}
        put('posts/%s/post.json' % pid, json.dumps(post, ensure_ascii=False).encode('utf-8'), 'post')
        (p / 'cloud.json').write_text(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M'), 'publish_at': post['publish_at'], 'pid': pid}), encoding='utf-8')
        print('예약 완료:', pid, '(릴스 포함)' if reel else '')
    if now_mode:
        gh('POST', repo('/actions/workflows/post.yml/dispatches'), {'ref': CONF['branch']})
        print('GitHub 에 지금 실행을 요청했습니다. 3~6분 뒤 쓰레드/인스타를 확인하세요.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
