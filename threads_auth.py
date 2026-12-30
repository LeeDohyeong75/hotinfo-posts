# -*- coding: utf-8 -*-
"""쓰레드 연결: 한 번만 하면 됩니다. 로그인 결과(토큰)는 이 PC의 threads_token.json 에만 저장되고 화면에 표시되지 않습니다."""
import sys, os, json, time, getpass, urllib.request, urllib.parse, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE / 'threads_app.json'
TOKEN = HERE / 'threads_token.json'
REDIRECT = 'https://localhost/'
HOSTS = ('https://graph.threads.net', 'https://graph.threads.com')


def call(method, path, params=None, data=None):
    last = None
    for h in HOSTS:
        url = h + path
        body = None
        if method == 'GET' and params:
            url += '?' + urllib.parse.urlencode(params)
        if method == 'POST':
            body = urllib.parse.urlencode(data or {}).encode('utf-8')
        req = urllib.request.Request(url, data=body, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')
            try: msg = json.loads(msg).get('error', {}).get('message', msg)
            except Exception: pass
            last = 'HTTP %s %s' % (e.code, str(msg)[:200])
            if e.code in (400, 401, 403): break      # 주소 문제가 아니라 내용 문제이므로 다른 주소로 바꿔 봐야 소용없습니다
        except Exception as e:
            last = str(e)[:150]
    raise RuntimeError(last or '연결 실패')


def load_app():
    if APP.is_file():
        d = json.loads(APP.read_text(encoding='utf-8'))
        if d.get('app_id') and d.get('app_secret'): return d
    print('Meta 개발자 화면에서 아래 두 값을 복사해 붙여 넣으세요. (채팅창에는 붙여 넣지 마세요)')
    app_id = input('Threads 앱 ID: ').strip()
    secret = getpass.getpass('Threads 앱 시크릿 코드 (입력해도 화면에 안 보입니다): ').strip()
    d = {'app_id': app_id, 'app_secret': secret}
    APP.write_text(json.dumps(d), encoding='utf-8')
    return d


def parse_code(text):
    text = text.strip().strip('"')
    if 'code=' in text:
        q = urllib.parse.urlparse(text).query or text.split('?', 1)[-1]
        code = urllib.parse.parse_qs(q).get('code', [''])[0]
    else:
        code = text
    return code.split('#')[0].strip()


def read_clipboard():
    import subprocess
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True, timeout=20)
        txt = out.stdout.decode('utf-8', 'replace').strip()
        return txt
    except Exception:
        return ''


def clear_clipboard():
    import subprocess
    try: subprocess.run(['powershell', '-NoProfile', '-Command', 'Set-Clipboard -Value " "'], timeout=20)
    except Exception: pass


def paste_mode():
    """Meta 앱 화면의 '사용자 토큰 생성기'에서 만든 토큰을 저장합니다. 붙여 넣지 않고 복사만 해 두면 프로그램이 클립보드에서 읽습니다."""
    print('1) Meta 개발자 화면에서 만든 토큰을 마우스로 선택해 복사(Ctrl+C)해 두세요.')
    print('2) 여기서는 아무것도 붙여 넣지 말고, 그냥 엔터 키만 누르세요. 프로그램이 복사된 토큰을 읽어 옵니다.')
    print('   (직접 붙여 넣고 싶으면 붙여 넣은 뒤 엔터를 눌러도 됩니다.)')
    typed = input('엔터: ').strip()
    tok = typed or read_clipboard()
    if len(tok) < 40 or ' ' in tok or '\n' in tok:
        print('복사된 토큰을 찾지 못했습니다. 토큰을 처음부터 끝까지 다시 복사하고 이 프로그램을 다시 실행하세요.'); return 1
    try:
        me = call('GET', '/v1.0/me', params={'fields': 'id,username', 'access_token': tok})
    except Exception as e:
        print('토큰 확인 실패:', e); return 2
    TOKEN.write_text(json.dumps({'access_token': tok, 'user_id': me.get('id'), 'username': me.get('username'),
                                 'expires_at': int(time.time()) + 60 * 24 * 3600 - 3600}), encoding='utf-8')
    if not typed: clear_clipboard()
    print()
    print('연결 완료. 로그인된 쓰레드 계정:', me.get('username'))
    if me.get('username') != 'hot_information_check':
        print('[주의] hot_information_check 가 아닙니다. threads_token.json 을 지우고 올바른 테스터 계정의 토큰으로 다시 하세요.')
    return 0


def main():
    if '--login' not in sys.argv:
        return paste_mode()
    app = load_app()
    auth = 'https://threads.com/oauth/authorize?' + urllib.parse.urlencode({
        'client_id': app['app_id'], 'redirect_uri': REDIRECT,
        'scope': 'threads_basic,threads_content_publish', 'response_type': 'code'})
    print()
    print('1) 크롬에서 "시크릿 창"을 새로 여세요. (Ctrl + Shift + N)')
    print('2) 시크릿 창 주소창에 아래 주소를 붙여 넣고 엔터를 누르세요.')
    print('3) hot_information_check 로 로그인하고 허용을 누르세요.')
    print('4) 마지막에 "연결할 수 없음" 화면이 나오는 것이 정상입니다. 그 화면의 주소창 전체를 복사하세요.')
    print()
    print(auth)
    print()
    raw = input('복사한 주소를 여기에 붙여 넣고 엔터: ')
    code = parse_code(raw)
    if not code:
        print('주소에서 code 를 찾지 못했습니다. 주소 전체를 복사했는지 확인하세요.'); return 1
    try:
        r = call('POST', '/oauth/access_token', data={'client_id': app['app_id'], 'client_secret': app['app_secret'],
                 'code': code, 'grant_type': 'authorization_code', 'redirect_uri': REDIRECT})
        short = r['access_token']
        uid = r.get('user_id')
        r2 = call('GET', '/access_token', params={'grant_type': 'th_exchange_token', 'client_secret': app['app_secret'],
                  'access_token': short})
        tok = r2['access_token']; exp = int(time.time()) + int(r2.get('expires_in', 5184000))
        me = call('GET', '/v1.0/me', params={'fields': 'id,username', 'access_token': tok})
    except Exception as e:
        print('연결 실패:', e)
        print('코드는 1시간 안에 한 번만 쓸 수 있습니다. 다시 실행해서 새로 로그인해 보세요.')
        return 2
    TOKEN.write_text(json.dumps({'access_token': tok, 'user_id': me.get('id') or uid, 'username': me.get('username'),
                                 'expires_at': exp}), encoding='utf-8')
    print()
    print('연결 완료. 로그인된 쓰레드 계정:', me.get('username'))
    if me.get('username') != 'hot_information_check':
        print('[주의] hot_information_check 가 아닙니다. 계정을 다시 확인하고 threads_token.json 을 지운 뒤 다시 실행하세요.')
    print('이 토큰은 약 60일 동안 쓸 수 있고, 프로그램이 알아서 갱신합니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
