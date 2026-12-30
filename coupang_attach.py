# -*- coding: utf-8 -*-
"""오늘 만든 글에 쿠팡 파트너스 상품 링크를 붙입니다. 주제와 관련된 키워드가 있을 때만 붙이고, 광고 문구를 첫 줄에 넣습니다.
 - 쿠팡_상품목록.txt : 키워드들 | 안내 문구 | 내 파트너스 링크        (API 키 없이 쓰는 방식)
 - 쿠팡_검색어.txt   : 키워드들 | 쿠팡 검색어 | 안내 문구(선택)      (API 키가 있으면 상품과 링크를 자동으로 찾음)
붙인 뒤에는 쓰레드 댓글(쓰레드_쿠팡.txt)과 유튜브 설명에만 들어갑니다. 인스타그램 캡션에는 링크를 넣지 않습니다."""
import sys, json, time, re
from pathlib import Path
import coupang_partners as C

HERE = Path(__file__).resolve().parent
OUT = HERE / 'output'
MANUAL = HERE / '쿠팡_상품목록.txt'
SEARCH = HERE / '쿠팡_검색어.txt'
URL_OK = re.compile(r'^https://(link\.coupang\.com|www\.coupang\.com|coupa\.ng)/')


def rows(path):
    if not path.is_file(): return []
    res = []
    for l in path.read_text(encoding='utf-8-sig').splitlines():
        l = l.strip()
        if not l or l.startswith('#'): continue
        parts = [p.strip() for p in l.split('|')]
        if len(parts) >= 2 and parts[0]: res.append(parts)
    return res


def topic_text(folder):
    t = []
    for n in ('쓰레드_글.txt', '인스타_캡션.txt', '유튜브_설명.txt'):
        f = folder / n
        if f.is_file(): t.append(f.read_text(encoding='utf-8'))
    return '\n'.join(t)


def hit(keys, text):
    ks = [k.strip() for k in keys.split(',') if k.strip()]
    return next((k for k in ks if k in text), None)


def find_manual(text):
    for p in rows(MANUAL):
        if len(p) < 3 or not URL_OK.match(p[2]): continue
        k = hit(p[0], text)
        if k: return {'keyword': k, 'label': p[1], 'url': p[2], 'how': '수동 링크'}
    return None


def find_api(text, conf):
    for p in rows(SEARCH):
        k = hit(p[0], text)
        if not k: continue
        try:
            items = C.search(p[1], limit=5, sub_id=conf.get('sub_id') or 'hotinfo')
        except Exception as e:
            print('   쿠팡 검색 실패:', str(e)[:120]); return None
        if not items: continue
        it = next((i for i in items if i['rocket']), items[0])
        return {'keyword': k, 'label': (p[2] if len(p) > 2 and p[2] else '관련 상품 보기'), 'url': it['url'],
                'product': it['name'], 'how': 'API'}
    return None


def attach(folder, conf):
    if (folder / 'coupang.json').exists(): return None
    text = topic_text(folder)
    m = find_manual(text) or (find_api(text, conf) if conf else None)
    if not m: return None
    reply = '%s\n\n%s\n%s' % (C.DISCLOSURE, m['label'], m['url'])
    (folder / '쓰레드_쿠팡.txt').write_text(reply + '\n', encoding='utf-8')
    yt = folder / '유튜브_설명.txt'
    if yt.is_file():
        lines = yt.read_text(encoding='utf-8').splitlines()
        add = [C.DISCLOSURE_VIDEO, '%s: %s' % (m['label'], m['url']), '']
        yt.write_text('\n'.join(lines[:1] + [''] + add + lines[1:]).rstrip() + '\n', encoding='utf-8')
    (folder / 'coupang.json').write_text(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M'), **m}, ensure_ascii=False), encoding='utf-8')
    return m


def main():
    if not (MANUAL.is_file() or SEARCH.is_file()):
        return 0
    conf = C.load_conf()
    today = time.strftime('%Y%m%d')
    fl = [p for p in sorted(OUT.glob('*')) if p.name.startswith(today) and '_auto' in p.name and (p / '쓰레드_글.txt').is_file()]
    n = 0
    for p in fl:
        m = attach(p, conf)
        if m:
            n += 1
            print('쿠팡 링크 붙임:', p.name, '| 키워드 "%s" | %s' % (m['keyword'], m['how']))
            if m.get('product'): print('   상품:', m['product'][:50])
    if not n: print('쿠팡 링크를 붙일 글이 없습니다. (주제와 맞는 키워드가 없음)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
