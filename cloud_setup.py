# -*- coding: utf-8 -*-
"""핫정보 체크를 GitHub 서버에 옮깁니다. 이 일을 한 번 해 두면 노트북이 꺼져 있어도 일요일~금요일 밤 9시에
서버가 알아서 주제 찾기 → 카드·영상 만들기 → 유튜브 예약 → 인스타·쓰레드·릴스 예약을 합니다.
프로그램을 고쳤거나 설정 파일(예약시간.txt, 쿠팡_상품목록.txt 등)을 바꾼 뒤에는 이 프로그램을 다시 실행하면 서버에도 반영됩니다.
옵션: --run 지금 한 번 시험 실행 / --status 최근 실행 결과 보기 / --notify-test 휴대폰 알림 시험"""
import sys, os, json, time, secrets as _sec, urllib.parse, urllib.request
from pathlib import Path
import cloud_queue as Q

HERE = Q.HERE
SKIP = {'__pycache__', 'output', 'today', '.venv', '_tmp', 'naver_profile'}
OPTIONAL = ['예약시간.txt', '음성속도.txt', '릴스.txt', '쿠팡_상품목록.txt', 'openai_voice.txt', 'openai_image_quality.txt',
            'openai_model.txt', '기사목록.txt', 'brand.png']
ONCE = ['used_articles.json']        # 서버가 매일 갱신하므로, 서버에 아직 없을 때만 올립니다

GEN = """name: gen
on:
  schedule:
    - cron: '0 12 * * 0-5'
  workflow_dispatch:
permissions:
  contents: write
concurrency:
  group: gen
  cancel-in-progress: false
jobs:
  gen:
    runs-on: ubuntu-latest
    timeout-minutes: 180
    env:
      TZ: Asia/Seoul
      PYTHONUTF8: '1'
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: install
        run: |
          sudo apt-get update -qq
          sudo apt-get install -y -qq ffmpeg fonts-noto-cjk
          pip install -q pillow google-api-python-client google-auth-oauthlib pynacl
      - name: secrets to files
        env:
          OPENAI_KEY: ${{ secrets.OPENAI_KEY }}
          YOUTUBE_TOKEN: ${{ secrets.YOUTUBE_TOKEN }}
          YOUTUBE_CLIENT: ${{ secrets.YOUTUBE_CLIENT }}
        run: |
          printf '%s' "$OPENAI_KEY" > openai_key.txt
          if [ -n "$YOUTUBE_TOKEN" ]; then printf '%s' "$YOUTUBE_TOKEN" > youtube_token.json; fi
          if [ -n "$YOUTUBE_CLIENT" ]; then printf '%s' "$YOUTUBE_CLIENT" > client_secret.json; fi
      - name: run
        run: python3 auto_run.py
        env:
          GH_TOKEN: ${{ secrets.GH_PAT }}
          THREADS_JSON: ${{ secrets.THREADS_JSON }}
          NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}
      - name: save state
        if: always()
        run: |
          git config user.name hotinfo-bot
          git config user.email bot@users.noreply.github.com
          mkdir -p logs
          if [ -f auto_log.txt ]; then sed -E 's/sk-[A-Za-z0-9_*.-]+/sk-***/g' auto_log.txt | tail -400 > logs/last_run.txt; fi
          git add used_articles.json logs/last_run.txt || true
          git diff --cached --quiet || (git commit -q -m state && git pull --rebase --autostash -q && git push -q)
"""


NETTEST = """name: nettest
on: workflow_dispatch
permissions:
  contents: write
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - run: python3 net_test.py
      - name: save
        run: |
          git config user.name hotinfo-bot
          git config user.email bot@users.noreply.github.com
          git add nettest_result.txt
          git diff --cached --quiet || (git commit -q -m nettest && git pull --rebase --autostash -q && git push -q)
"""


def q(path): return urllib.parse.quote(path)


def program_files():
    res = []
    for p in sorted(HERE.glob('*.py')): res.append(p)
    for p in sorted((HERE / 'app').rglob('*')):
        if p.is_file() and not (set(p.relative_to(HERE).parts) & SKIP) and p.suffix != '.pyc': res.append(p)
    for n in OPTIONAL:
        if (HERE / n).is_file(): res.append(HERE / n)
    for p in sorted((HERE / '주제').glob('*.json')): res.append(p)      # AI 에게 보여 주는 '형식 예시'
    return res


def upload_all():
    files = program_files()
    print('프로그램 파일 %d개를 서버에 올립니다. (처음에는 몇 분 걸립니다)' % len(files))
    n = 0; bad = []
    for i, p in enumerate(files, 1):
        rel = p.relative_to(HERE).as_posix()
        for attempt in range(6):             # 인터넷이 잠깐 끊겨도 같은 파일을 다시 시도합니다
            try:
                if Q.put(q(rel), p.read_bytes(), 'program'): n += 1
                break
            except Exception as e:
                if attempt == 5: bad.append(rel); print('  실패:', rel, str(e)[:100])
                else: time.sleep(2 + 3 * attempt)
        if i % 20 == 0: print('  %d/%d' % (i, len(files)))
    if bad:
        print('\n%d개 파일을 올리지 못했습니다. 인터넷 문제일 수 있으니 클라우드_켜기.bat 을 한 번 더 실행하세요. (이미 올라간 파일은 건너뜁니다)' % len(bad))
        return False
    for name in ONCE:
        f = HERE / name
        if f.is_file() and not Q.gh('GET', Q.repo('/contents/' + q(name))):
            Q.put(q(name), f.read_bytes(), 'state')
    print('서버 프로그램을 최신으로 맞췄습니다. (바뀐 파일 %d개)' % n)
    return True


def set_secrets():
    sys.path.insert(0, str(HERE / 'app'))
    from lifemoney.openai_tts import find_key
    key = find_key(HERE)
    if key: Q.set_secret('OPENAI_KEY', key)
    else: print('  [주의] OpenAI 키(openai_key.txt)가 없어 서버에서 글을 만들 수 없습니다.')
    Q.set_secret('GH_PAT', Q.CONF['token'])
    if (HERE / 'threads_token.json').is_file():
        import threads_post
        th = threads_post.token()
        if th: Q.set_secret('THREADS_JSON', json.dumps(th))
    for sec, name in (('YOUTUBE_TOKEN', 'youtube_token.json'), ('YOUTUBE_CLIENT', 'client_secret.json')):
        f = HERE / name
        if f.is_file(): Q.set_secret(sec, f.read_text(encoding='utf-8'))
        elif sec == 'YOUTUBE_TOKEN': print('  [주의] 유튜브 로그인 정보가 없어 유튜브 예약은 건너뜁니다. 유튜브올리기.bat 으로 로그인한 뒤 다시 실행하세요.')
    nf = HERE / '알림주소.txt'
    if not nf.is_file():
        nf.write_text('hotinfo-' + _sec.token_hex(8) + '\n', encoding='utf-8')
        print('\n휴대폰 알림용 주소를 새로 만들었습니다:', nf.read_text(encoding='utf-8').strip())
        print('  휴대폰에 "ntfy" 앱을 설치하고, + 를 눌러 위 주소를 그대로 입력(구독)하세요. 그러면 문제가 생길 때 휴대폰에 알림이 옵니다.')
    Q.set_secret('NTFY_TOPIC', nf.read_text(encoding='utf-8').strip().splitlines()[0])


def notify_test():
    nf = HERE / '알림주소.txt'
    if not nf.is_file():
        print('알림주소.txt 가 없습니다. 먼저 클라우드_켜기.bat 을 실행하세요.'); return 1
    topic = nf.read_text(encoding='utf-8').strip().splitlines()[0]
    req = urllib.request.Request('https://ntfy.sh/' + topic, data='핫정보 체크 알림 시험입니다. 이 글이 보이면 정상입니다.'.encode('utf-8'),
                                 method='POST', headers={'Title': 'HotInfo Check test'})
    urllib.request.urlopen(req, timeout=20).read()
    print('시험 알림을 보냈습니다. 휴대폰 ntfy 앱에 알림이 왔는지 확인하세요.'); return 0


def status():
    r = Q.gh('GET', Q.repo('/actions/runs?per_page=8'))
    runs = (r or {}).get('workflow_runs', [])
    if not runs: print('실행 기록이 없습니다.'); return 0
    for x in runs:
        print('%s | %-5s | %s | %s' % (x['created_at'][:16].replace('T', ' ') + ' UTC', x['name'], x['status'], x.get('conclusion') or '진행 중'))
    print('자세한 화면: https://github.com/%s/%s/actions' % (Q.CONF['user'], Q.CONF['repo']))
    return 0


def main():
    if not Q.CONF:
        print('GitHub 연결이 안 되어 있습니다. github_register.bat 을 먼저 실행하세요.'); return 1
    if '--notify-test' in sys.argv: return notify_test()
    if '--status' in sys.argv: return status()
    if '--nettest' in sys.argv:
        Q.gh('POST', Q.repo('/actions/workflows/nettest.yml/dispatches'), {'ref': Q.CONF['branch']})
        print('서버에서 한국 사이트 접속 확인을 시작했습니다. 1~2분 뒤 끝납니다. 끝나면 Claude 에게 "점검 끝"이라고 알려 주세요.'); return 0
    if '--run' in sys.argv:
        Q.gh('POST', Q.repo('/actions/workflows/gen.yml/dispatches'), {'ref': Q.CONF['branch']})
        print('서버에서 지금 한 번 실행하도록 요청했습니다. 15~40분 걸립니다.')
        print('진행 상황: https://github.com/%s/%s/actions' % (Q.CONF['user'], Q.CONF['repo']))
        print('(이 시험은 실제로 내일 올릴 글을 만들고 예약까지 합니다)')
        return 0
    if not upload_all(): return 1
    Q.sync()                      # 올리기 프로그램, 인스타·쓰레드 연결 정보
    set_secrets()
    Q.put('.github/workflows/gen.yml', GEN.encode('utf-8'), 'update schedule')
    Q.put('.github/workflows/nettest.yml', NETTEST.encode('utf-8'), 'nettest')
    print('\n완료! 이제 서버가 일요일~금요일 밤 9시(한국시간)에 알아서 만들고 예약합니다. 노트북은 꺼져 있어도 됩니다.')
    print('먼저 시험해 보려면 클라우드_시험.bat 을 실행하세요.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('실패:', str(e)[:300]); sys.exit(1)
