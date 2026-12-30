# -*- coding: utf-8 -*-
"""GitHub 보관함 연결 등록. 토큰은 복사해 두기만 하면 프로그램이 클립보드에서 읽습니다."""
import sys, json, urllib.request, urllib.error, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONF = HERE / 'github_config.json'


def clip():
    try:
        o = subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True, timeout=20)
        return o.stdout.decode('utf-8', 'replace').strip()
    except Exception:
        return ''


def api(token, path):
    req = urllib.request.Request('https://api.github.com' + path, headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json', 'User-Agent': 'hotinfo'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))


def main():
    user = input('GitHub 사용자 이름(로그인 이름)을 입력하고 엔터: ').strip()
    repo = input('보관함 이름 (그냥 엔터면 hotinfo-posts): ').strip() or 'hotinfo-posts'
    print('GitHub에서 만든 토큰을 복사(Ctrl+C)해 두었으면, 아무것도 붙여 넣지 말고 엔터만 누르세요.')
    typed = input('엔터: ').strip()
    token = typed or clip()
    if len(token) < 30 or ' ' in token:
        print('복사된 토큰을 찾지 못했습니다. 토큰을 다시 복사하고 다시 실행하세요.'); return 1
    try:
        r = api(token, '/repos/%s/%s' % (user, repo))
    except urllib.error.HTTPError as e:
        print('연결 실패 (HTTP %s). 사용자 이름, 보관함 이름, 토큰의 보관함 선택을 확인하세요.' % e.code); return 2
    except Exception as e:
        print('연결 실패:', str(e)[:100]); return 2
    if r.get('private'):
        print('[주의] 보관함이 비공개입니다. 사진을 인스타가 가져가려면 Public 이어야 합니다.')
    perms = r.get('permissions') or {}
    if not perms.get('push'):
        print('[주의] 쓰기 권한이 없습니다. 토큰의 Contents 권한을 Read and write 로 하세요.')
    CONF.write_text(json.dumps({'user': user, 'repo': repo, 'token': token, 'branch': r.get('default_branch', 'main')}), encoding='utf-8')
    if not typed:
        try: subprocess.run(['powershell', '-NoProfile', '-Command', 'Set-Clipboard -Value " "'], timeout=20)
        except Exception: pass
    print('연결 완료:', r.get('full_name'), '(공개)' if not r.get('private') else '(비공개)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
