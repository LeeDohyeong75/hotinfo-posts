# -*- coding: utf-8 -*-
"""GitHub 서버에서 한국 사이트들이 열리는지 '확인만' 합니다. 결과는 nettest_result.txt 에 남습니다."""
import urllib.request, urllib.error, time, sys
URLS = [
    ('대조군 구글', 'https://www.google.com/'),
    ('대조군 네이버', 'https://www.naver.com/'),
    ('정책브리핑 보도자료 목록', 'https://www.korea.kr/briefing/pressReleaseList.do'),
    ('정책브리핑 정책뉴스 목록', 'https://www.korea.kr/news/policyNewsList.do'),
    ('공공데이터포털', 'https://www.data.go.kr/'),
    ('공공데이터 API 서버', 'https://apis.data.go.kr/'),
    ('고용노동부', 'https://www.moel.go.kr/'),
    ('보건복지부', 'https://www.mohw.go.kr/'),
    ('행정안전부', 'https://www.mois.go.kr/'),
    ('국토교통부', 'https://www.molit.go.kr/'),
    ('금융위원회', 'https://www.fsc.go.kr/'),
    ('국세청', 'https://www.nts.go.kr/'),
]
lines = ['GitHub 서버에서 접속 확인 (%s)' % time.strftime('%Y-%m-%d %H:%M')]
try:
    ip = urllib.request.urlopen('https://ipinfo.io/country', timeout=10).read().decode().strip()
    lines.append('서버 위치(국가 코드): ' + ip)
except Exception as e:
    lines.append('서버 위치 확인 실패: ' + str(e)[:60])
for name, url in URLS:
    t = time.time()
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        with urllib.request.urlopen(req, timeout=15) as r:
            n = len(r.read(200000)); res = '열림 HTTP %s, %d바이트' % (r.status, n)
    except urllib.error.HTTPError as e:
        res = '응답은 옴 HTTP %s' % e.code
    except Exception as e:
        res = '실패 ' + str(e)[:60]
    lines.append('%-22s %-34s %.1f초' % (name, res, time.time() - t))
open('nettest_result.txt', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
