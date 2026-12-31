# -*- coding: utf-8 -*-
"""유튜브 로그인을 처음부터 다시 합니다. '핫정보 체크' 채널로 로그인한 것이 확인될 때만 저장합니다."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKEN = ROOT / 'youtube_token.json'
CLIENT = ROOT / 'client_secret.json'
SCOPES = ['https://www.googleapis.com/auth/youtube.upload',
          'https://www.googleapis.com/auth/youtube.readonly']      # readonly: 어느 채널인지 확인하는 용도
WANT = '핫정보'


def main():
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    if not CLIENT.exists():
        print('client_secret.json 파일이 이 폴더에 없습니다.'); return 1
    print('브라우저가 열립니다. 아래 순서대로 눌러 주세요.')
    print(' 1) 구글 계정을 고릅니다.')
    print(' 2) 채널(브랜드 계정)을 고르는 화면이 나오면 "핫정보 체크" 를 고릅니다.  (개인 채널 "이도형" 이 아닙니다)')
    print(' 3) "확인되지 않은 앱" 경고가 나오면 [고급] -> [이동] 을 누르고, 모든 권한을 허용합니다.')
    print()
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    c = flow.run_local_server(port=0, prompt='consent select_account',
                              success_message='로그인이 끝났습니다. 이 창을 닫고 검은 창으로 돌아가세요.')
    try:
        life = (getattr(flow, 'oauth2session', None).token or {}).get('refresh_token_expires_in')     # 있으면 '테스트 상태' 로그인(7일)
    except Exception:
        life = None
    try:
        yt = build('youtube', 'v3', credentials=c)
        items = yt.channels().list(part='snippet', mine=True).execute().get('items') or []
    except Exception as e:
        print('실패: 채널을 확인하지 못했습니다:', str(e)[:200]); return 1
    titles = [(i.get('snippet') or {}).get('title', '') for i in items]
    print('로그인된 유튜브 채널:', ', '.join(titles) or '(없음)')
    if not any(WANT in t for t in titles):
        print('\n[다시 해 주세요] 이 로그인은 "핫정보 체크" 채널이 아닙니다. 저장하지 않았습니다.')
        print('유튜브_다시로그인.bat 을 다시 실행하고, 채널 고르는 화면에서 "핫정보 체크" 를 선택하세요.')
        return 2
    TOKEN.write_text(c.to_json(), encoding='utf-8')
    print('\n확인 완료: "핫정보 체크" 채널로 로그인했습니다. 저장했습니다.')
    if life:
        print('\n[주의] 이 로그인은 약 %d일 뒤에 다시 풀립니다. 구글 "앱 게시"가 이 로그인에 아직 적용되지 않았습니다.' % max(1, round(int(life) / 86400)))
    else:
        print('이 로그인은 오래 유지되는 방식입니다. (7일 만료 없음)')
    return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
