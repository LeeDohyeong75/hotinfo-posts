# -*- coding: utf-8 -*-
"""인스타그램 토큰 등록. 토큰은 복사해 두기만 하면 프로그램이 클립보드에서 읽습니다."""
import sys, json, subprocess, urllib.request, urllib.parse, urllib.error, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN = HERE / 'instagram_token.json'
VER = 'v22.0'


def clip():
    try:
        o = subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True, timeout=20)
        return o.stdout.decode('utf-8', 'replace').strip()
    except Exception:
        return ''


def get(url, params):
    with urllib.request.urlopen(url + '?' + urllib.parse.urlencode(params), timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))


def main():
    print('Meta 개발자 화면에서 인스타그램 토큰을 복사(Ctrl+C)해 두었으면, 아무것도 붙여 넣지 말고 엔터만 누르세요.')
    typed = input('엔터: ').strip()
    tok = typed or clip()
    if len(tok) < 40 or ' ' in tok:
        print('복사된 토큰을 찾지 못했습니다. 토큰을 다시 복사하고 다시 실행하세요.'); return 1
    uid = input('인스타그램 계정 번호 (그냥 엔터면 17841467196289066): ').strip() or '17841467196289066'
    found = None
    errs = []
    for host, path in (('instagram', 'https://graph.instagram.com/%s/%s' % (VER, uid)), ('facebook', 'https://graph.facebook.com/%s/%s' % (VER, uid))):
        try:
            r = get(path, {'fields': 'username', 'access_token': tok})
            found = (host, r.get('username') or '?'); break
        except urllib.error.HTTPError as e:
            errs.append('%s HTTP %s %s' % (host, e.code, e.read().decode('utf-8', 'replace')[:160]))
        except Exception as e:
            errs.append('%s %s' % (host, str(e)[:100]))
    if not found:
        print('확인 실패. 아래 내용을 알려 주세요(토큰은 표시되지 않습니다):')
        for e in errs: print(' -', e)
        return 2
    TOKEN.write_text(json.dumps({'access_token': tok, 'user_id': uid, 'username': found[1], 'host': found[0],
                                 'expires_at': 0 if found[0] == 'facebook' else int(time.time()) + 59 * 86400}), encoding='utf-8')
    if not typed:
        try: subprocess.run(['powershell', '-NoProfile', '-Command', 'Set-Clipboard -Value " "'], timeout=20)
        except Exception: pass
    print('연결 완료. 인스타그램 계정:', found[1], '(방식: %s)' % found[0])
    return 0


if __name__ == '__main__':
    sys.exit(main())
