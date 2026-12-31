# -*- coding: utf-8 -*-
"""Upload finished Shorts to YouTube as PRIVATE. You press publish in YouTube Studio."""
import sys, json, glob, os
from pathlib import Path
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output'
SCOPE = 'https://www.googleapis.com/auth/youtube.upload'     # 로그인 권한은 yt_login.py 가 정합니다
TOKEN = ROOT / 'youtube_token.json'
CLIENT = ROOT / 'client_secret.json'
SCHED = ROOT / '예약시간.txt'
KST = timezone(timedelta(hours=9))


def slots(n):
    """예약시간.txt (예: 07:30,12:10,18:10) -> 내일 그 시각들(UTC). 파일이 없으면 예약 없이 비공개로만 올립니다."""
    if not SCHED.exists():
        return [None] * n
    raw = SCHED.read_text(encoding='utf-8-sig').strip().splitlines()
    times = [t.strip() for t in (raw[0] if raw else '').split(',') if t.strip()]
    day = (datetime.now(KST) - timedelta(hours=6) + timedelta(days=1)).date()   # 자정 직후에 늦게 돌아도 '내일'은 같은 날
    out = []
    for t in times[:n]:
        try:
            h, m = t.split(':')
            dt = datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=KST)
            out.append(dt.astimezone(timezone.utc))
        except Exception:
            out.append(None)
    return out + [None] * (n - len(out))


AUTO = '--auto' in sys.argv      # 사람이 없는 자동 실행: 질문·로그인 창 없이 진행


def creds():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    c = None
    if TOKEN.exists():
        try:
            c = Credentials.from_authorized_user_file(str(TOKEN))      # 저장된 권한 그대로 사용
        except Exception:
            TOKEN.unlink(missing_ok=True)
    if c and c.expired and c.refresh_token:
        try:
            c.refresh(Request())
            TOKEN.write_text(c.to_json(), encoding='utf-8')
        except Exception:
            TOKEN.unlink(missing_ok=True)
            c = None
    if not c or not c.valid:
        if AUTO:
            raise RuntimeError('LOGIN_NEEDED')
        print('유튜브 로그인이 없거나 풀렸습니다. 먼저 "유튜브_다시로그인.bat" 을 실행해 로그인하세요.')
        sys.exit(1)
    return c


WANT = '핫정보'


def channel_ok(yt):
    """True: 핫정보 체크 채널 / False: 다른 채널 / None: 확인할 수 없음(옛 로그인이거나 인터넷 문제)."""
    try:
        items = yt.channels().list(part='snippet', mine=True).execute().get('items') or []
    except Exception as e:
        print('  (채널 확인 실패: %s)' % str(e)[:160])
        return None
    titles = [(i.get('snippet') or {}).get('title', '') for i in items]
    print('  로그인된 유튜브 채널:', ', '.join(titles) or '(없음)')
    return any(WANT in t for t in titles)


def read_text(folder):
    t = (folder / '유튜브_설명.txt').read_text(encoding='utf-8').strip().splitlines()
    title = t[0].strip()[:100]
    desc = '\n'.join(t[1:]).strip()[:4900]
    tags = [w.lstrip('#') for w in desc.split() if w.startswith('#')][:12]
    return title, desc, tags


def upload(folder, yt, when=None):
    from googleapiclient.http import MediaFileUpload
    marker = folder / 'youtube.json'
    title, desc, tags = read_text(folder)
    marker.write_text(json.dumps({'state': 'upload_started', 'title': title}, ensure_ascii=False), encoding='utf-8')
    def run(publish_at):
        status = {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False}
        if publish_at:
            status['publishAt'] = publish_at.strftime('%Y-%m-%dT%H:%M:%S.000Z')
        req = yt.videos().insert(
            part='snippet,status',
            body={'snippet': {'title': title, 'description': desc, 'tags': tags, 'categoryId': '25'}, 'status': status},
            media_body=MediaFileUpload(str(folder / '쇼츠영상.mp4'), mimetype='video/mp4', resumable=True))
        res = None
        while res is None:
            _, res = req.next_chunk(num_retries=0)
        return res
    try:
        res = run(when)
    except Exception as e:
        if when and 'publishAt' in str(e):
            print('  (예약 시간을 거부해서 비공개로만 올립니다)')
            when = None
            res = run(None)
        else:
            raise
    sn = res.get('snippet') or {}; st = res.get('status') or {}
    print('  [확인] 채널: %s (%s) | 상태: %s / %s | 예약: %s' % (sn.get('channelTitle'), sn.get('channelId'), st.get('uploadStatus'), st.get('privacyStatus'), st.get('publishAt')))
    marker.write_text(json.dumps({'state': 'uploaded', 'video_id': res['id'], 'privacy': 'private',
                                  'publish_at': when.isoformat() if when else None,
                                  'title': title}, ensure_ascii=False), encoding='utf-8')
    return res['id']


def main():
    from googleapiclient.discovery import build
    folders = sorted(p for p in OUT.glob('*') if (p / '쇼츠영상.mp4').exists() and (p / '유튜브_설명.txt').exists())
    todo = [p for p in folders if not (p / 'youtube.json').exists() or (p / 'youtube.json').stat().st_mtime < (p / '쇼츠영상.mp4').stat().st_mtime - 2]
    if not todo:
        print('올릴 새 영상이 없습니다. (이미 올렸거나 만들기를 아직 안 했습니다)')
        return 0
    if AUTO:
        today = datetime.now(KST).strftime('%Y%m%d')
        todo = [p for p in todo if p.name.startswith(today)]
        if not todo:
            print('올릴 새 영상이 없습니다.'); return 0
    when = slots(len(todo))
    print('올릴 영상:')
    for p, w in zip(todo, when):
        t = w.astimezone(KST).strftime('%m월 %d일 %H:%M 공개 예약') if w else '비공개로만 올림(공개는 Studio에서)'
        print(' -', p.name, '|', read_text(p)[0], '|', t)
    if not AUTO and input('\n위 영상을 유튜브에 올릴까요? (y 입력 후 엔터): ').strip().lower() != 'y':
        print('취소했습니다.')
        return
    try:
        yt = build('youtube', 'v3', credentials=creds())
    except RuntimeError as e:
        if 'LOGIN_NEEDED' in str(e):
            print('실패: 유튜브 로그인이 풀렸습니다. 유튜브_다시로그인.bat 을 실행해 로그인해 주세요.'); return 3
        raise
    ok = channel_ok(yt)
    if ok is False:
        print('실패: 로그인된 채널이 "핫정보 체크"가 아니어서 올리지 않았습니다. 유튜브_다시로그인.bat 을 실행해 핫정보 체크 채널을 고르세요.'); return 4
    if ok is None:
        print('실패: 어느 채널인지 확인하지 못해 올리지 않았습니다(옛 로그인이거나 인터넷 문제). 유튜브_다시로그인.bat 을 한 번 실행하세요.'); return 3
    for p, w in zip(todo, when):
        try:
            vid = upload(p, yt, w)
            print('완료:', p.name, '->', 'https://studio.youtube.com/video/%s/edit' % vid)
        except Exception as e:
            print('실패:', p.name, type(e).__name__, str(e)[:300])
            print('Studio에서 올라갔는지 확인한 뒤, 그 폴더의 youtube.json 을 지우고 다시 하세요.')
    print('\n올리기가 끝났습니다. YouTube Studio 에서 예약 시간과 상태를 한 번 확인하세요.')
    return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
