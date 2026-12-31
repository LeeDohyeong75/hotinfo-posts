# -*- coding: utf-8 -*-
"""서버에 예약돼 있지만 아직 안 올라간 인스타그램·쓰레드 글을 골라 취소합니다.
(유튜브에 이미 올라간 영상은 이 프로그램으로 지울 수 없습니다. YouTube Studio 에서 직접 비공개로 바꾸세요.)"""
import sys, json, base64
from datetime import datetime, timezone, timedelta
import cloud_queue as Q

KST = timezone(timedelta(hours=9))
MAX_LATE = 20 * 3600          # cloud_post.py 와 같은 기준: 이보다 오래 늦은 글은 어차피 올리지 않습니다


def _json(path):
    r = Q.gh('GET', Q.repo('/contents/' + path))
    if not r or 'content' not in r: return None
    return json.loads(base64.b64decode(r['content']).decode('utf-8'))


def pending():
    root = Q.gh('GET', Q.repo('/contents/posts')) or []
    limit = (datetime.now(KST) - timedelta(days=3)).strftime('%Y%m%d')
    now = datetime.now(timezone.utc).timestamp()
    out = []
    for d in root:
        if d.get('type') != 'dir' or d['name'][:8] < limit: continue
        files = Q.gh('GET', Q.repo('/contents/posts/' + d['name'])) or []
        names = {f['name'] for f in files}
        if 'post.json' not in names: continue
        p = _json('posts/%s/post.json' % d['name']) or {}
        done = _json('posts/%s/done.json' % d['name']) if 'done.json' in names else {}
        need = ['threads', 'instagram'] + (['threads_reply'] if p.get('threads_reply') else []) + (['instagram_reel'] if p.get('reel') else [])
        if all(k in (done or {}) for k in need): continue            # 이미 다 올라갔거나 취소됨
        at = p.get('publish_at') or 0
        if now - at > MAX_LATE: continue                              # 너무 지난 글은 어차피 안 올라감
        title = (p.get('threads_text') or p.get('ig_caption') or '').strip().splitlines()[0:1]
        out.append({'pid': d['name'], 'at': at, 'title': (title[0] if title else '')[:44], 'done': done or {}, 'need': need})
    out.sort(key=lambda x: (x['at'], x['pid']))
    return out


def cancel(item):
    done = dict(item['done'])
    for k in ('threads', 'threads_reply', 'instagram', 'instagram_reel'):
        done.setdefault(k, 'cancel')
    Q.put('posts/%s/done.json' % item['pid'], json.dumps(done, ensure_ascii=False).encode('utf-8'), 'cancel')


def main():
    if not Q.CONF:
        print('GitHub 연결이 안 되어 있습니다. github_register.bat 을 먼저 실행하세요.'); return 1
    items = pending()
    if not items:
        print('취소할 예약 글이 없습니다. (이미 올라갔거나 예약된 글이 없습니다)'); return 0
    print('서버에 예약돼 있고 아직 안 올라간 글입니다:\n')
    for i, it in enumerate(items, 1):
        t = datetime.fromtimestamp(it['at'], KST).strftime('%m월 %d일 %H:%M')
        print(' %d) %s | %s' % (i, t, it['title']))
    ans = input('\n취소할 번호를 입력하세요. 여러 개는 띄어쓰기로, 전부는 all, 그만두려면 그냥 엔터: ').strip().lower()
    if not ans:
        print('아무것도 취소하지 않았습니다.'); return 0
    if ans == 'all': pick = list(range(len(items)))
    else:
        try: pick = sorted({int(x) - 1 for x in ans.replace(',', ' ').split()})
        except ValueError:
            print('숫자만 입력해 주세요. 아무것도 취소하지 않았습니다.'); return 1
        if any(n < 0 or n >= len(items) for n in pick):
            print('목록에 없는 번호입니다. 아무것도 취소하지 않았습니다.'); return 1
    for n in pick:
        cancel(items[n])
        print('취소했습니다: %s' % items[n]['title'])
    print('\n인스타그램·쓰레드는 취소됐습니다.')
    print('유튜브에 이미 예약된 영상은 이 프로그램으로 지울 수 없습니다. YouTube Studio -> 콘텐츠 -> 예약됨 에서 같은 주제의 영상을 비공개로 바꾸세요.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('실패:', str(e)[:300]); sys.exit(1)
