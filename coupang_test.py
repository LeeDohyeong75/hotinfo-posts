# -*- coding: utf-8 -*-
"""쿠팡 연결 시험. 글을 만들거나 올리지 않고, 샘플 문장에 링크가 어떻게 붙는지만 보여 줍니다."""
import sys
import coupang_partners as C
import coupang_attach as A


def main():
    if not A.MANUAL.is_file() and not A.SEARCH.is_file():
        print('쿠팡_상품목록.txt 가 없습니다. 쿠팡_상품목록_예시.txt 의 이름을 쿠팡_상품목록.txt 로 바꾸세요.'); return 1
    rows = A.rows(A.MANUAL)
    print('읽은 링크 줄: %d개' % len(rows))
    for p in rows:
        ok = len(p) >= 3 and A.URL_OK.match(p[2])
        print(' -', p[0][:30], '|', (p[1] if len(p) > 1 else '')[:20], '|', (p[2] if len(p) > 2 else '(링크 없음)')[:40], '' if ok else '  <-- 쿠팡 링크 형식이 아닙니다')
    sample = ' '.join(sys.argv[1:]) or '이번 겨울 한파 대책 정리'
    print('\n시험 문장: "%s"' % sample)
    m = A.find_manual(sample)
    if not m:
        print('이 문장에는 붙는 링크가 없습니다. (키워드가 문장에 없음)'); return 0
    print('\n[쓰레드 댓글로 올라갈 내용]')
    print('%s\n\n%s\n%s' % (C.DISCLOSURE, m['label'], m['url']))
    print('\n[유튜브 설명 맨 위에 들어갈 내용]')
    print('%s\n%s: %s' % (C.DISCLOSURE_VIDEO, m['label'], m['url']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
