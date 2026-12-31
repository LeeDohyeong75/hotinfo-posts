# -*- coding: utf-8 -*-
"""핫정보 체크 · 자동 실행(사람이 없어도 됨). 주제 찾기 → 카드·영상 만들기 → 유튜브 예약 → 인스타·쓰레드 예약.
질문은 하지 않고 모두 '예'로 진행합니다. 기록은 auto_log.txt, 결과 요약은 자동실행_결과.txt 에 남습니다.
문제가 있으면 결과 파일을 메모장으로 자동으로 엽니다."""
import sys, os, re, subprocess, time, json
from pathlib import Path
from datetime import datetime

HERE = Path(__file__).resolve().parent
LOG = HERE / 'auto_log.txt'
RESULT = HERE / '자동실행_결과.txt'
OUT = HERE / 'output'
ENV = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
CLOUD = os.environ.get('GITHUB_ACTIONS') == 'true'      # GitHub 서버에서 돌고 있으면 True (노트북 불필요)


def log(f, s):
    f.write(s + '\n'); f.flush()


def run(f, title, args, timeout):
    log(f, '\n===== %s | %s =====' % (title, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    start = f.tell()
    try:
        r = subprocess.run([sys.executable] + args, cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                           env=ENV, timeout=timeout)
        rc = r.returncode
    except subprocess.TimeoutExpired:
        rc = -9; log(f, '[시간 초과: %d분을 넘겨 멈췄습니다]' % (timeout // 60))
    f.flush()
    with open(LOG, 'rb') as rf:
        rf.seek(start); text = rf.read().decode('utf-8', 'replace')
    return rc, text


def notify(_title, msg):
    """휴대폰 알림(ntfy). NTFY_TOPIC 을 등록해 둔 경우에만 보냅니다."""
    topic = os.environ.get('NTFY_TOPIC', '').strip()
    if not topic: return
    import urllib.request
    try:
        req = urllib.request.Request('https://ntfy.sh/' + topic, data=msg.encode('utf-8'), method='POST',
                                     headers={'Title': 'HotInfo Check - problem', 'Priority': 'high', 'Tags': 'warning'})
        urllib.request.urlopen(req, timeout=20).read()
        print('(휴대폰 알림을 보냈습니다)')
    except Exception as e:
        print('(휴대폰 알림 실패: %s)' % str(e)[:80])


def main():
    today = datetime.now().strftime('%Y%m%d')
    steps = []     # (이름, 결과, 설명)
    with open(LOG, 'a+', encoding='utf-8') as f:
        log(f, '\n\n################ 자동 실행 시작 %s ################' % datetime.now().strftime('%Y-%m-%d %H:%M'))
        if CLOUD and os.environ.get('THREADS_JSON'):
            rc, t = run(f, '0 쓰레드 연결 연장', ['cloud_queue.py', '--refresh-threads'], 10 * 60)
            if rc != 0 or '실패' in t:
                steps.append(('쓰레드 연결', False, '쓰레드 연결을 연장하지 못했습니다. 내 컴퓨터에서 threads_login.bat 후 클라우드_켜기.bat 을 실행하세요.'))
        rc, t = run(f, '1 주제 찾기', ['auto_news.py'], 45 * 60)
        if rc != 0:
            msg = '기사 후보를 찾지 못했습니다.'
            if re.search(r'429|no credits|insufficient_quota', t): msg = 'OpenAI 충전금이 부족합니다. platform.openai.com 에서 충전해 주세요.'
            elif re.search(r'401|invalid_api_key|Incorrect API key', t): msg = 'OpenAI 키가 맞지 않습니다. 키등록.bat 을 다시 실행하세요.'
            steps.append(('주제 찾기', False, msg))
        else:
            steps.append(('주제 찾기', True, ''))
            rc, t = run(f, '2 카드·영상 만들기', ['make_post.py', '--dir', 'today'], 120 * 60)
            m = re.search(r'(\d+)/(\d+)개 완료', t)
            made = int(m.group(1)) if m else 0
            steps.append(('카드·영상 만들기', made > 0, '%s개 만들었습니다.' % made if made else '만들어진 것이 없습니다.'))
            if made:
                if (HERE / 'client_secret.json').is_file():
                    rc, t = run(f, '3 유튜브 예약', ['yt_upload.py', '--auto'], 60 * 60)
                    bad = rc != 0 or re.search(r'^실패', t, re.M)
                    why = {3: '유튜브 로그인 확인이 필요합니다. 내 컴퓨터에서 유튜브_다시로그인.bat 을 실행하세요.', 4: '유튜브 로그인이 핫정보 체크 채널이 아닙니다. 유튜브_다시로그인.bat 을 실행해 핫정보 체크를 고르세요.'}.get(rc) or ('' if not bad else '일부 영상이 올라가지 않았습니다. auto_log.txt 를 확인하세요.')
                    steps.append(('유튜브 예약', not bad, why or '완료'))
                if CLOUD or (HERE / 'github_config.json').is_file():
                    rc, t = run(f, '4 인스타그램·쓰레드 예약', ['cloud_queue.py', '--yes'], 30 * 60)
                    bad = rc != 0 or '실패' in t
                    steps.append(('인스타그램·쓰레드 예약', not bad, '완료' if not bad else '예약 중 문제가 있었습니다. auto_log.txt 를 확인하세요.'))
        log(f, '################ 자동 실행 끝 ################')
    ok = all(s[1] for s in steps)
    lines = ['핫정보 체크 자동 실행 결과 (%s)' % datetime.now().strftime('%Y-%m-%d %H:%M'), '']
    for n, good, why in steps:
        lines.append('%s %s %s' % ('[완료]' if good else '[문제]', n, ('- ' + why) if why else ''))
    lines += ['', '자세한 기록: auto_log.txt' if not ok else '모두 정상입니다. 내일 올라갈 글이 예약되었습니다.']
    RESULT.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    if CLOUD:
        sm = os.environ.get('GITHUB_STEP_SUMMARY')
        if sm:
            try:
                with open(sm, 'a', encoding='utf-8') as g: g.write('\n'.join(lines) + '\n')
            except Exception: pass
        if not ok:
            try: print('\n----- auto_log.txt 끝부분 -----\n' + '\n'.join(LOG.read_text(encoding='utf-8', errors='replace').splitlines()[-120:]))
            except Exception: pass
            notify('핫정보 체크 자동 실행 문제', '\n'.join(l for l in lines if l.startswith('[문제]')) or '자동 실행에 문제가 있었습니다. GitHub 의 Actions 화면을 확인하세요.')
    if not ok and os.name == 'nt':
        try: os.startfile(str(RESULT))
        except Exception: pass
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
