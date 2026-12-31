# -*- coding: utf-8 -*-
"""핫정보 체크 · 오늘 뉴스 자동 만들기 (공식 자료만).
1) 오늘/어제 나온 정부 공식 보도자료 후보를 찾고  2) 원문 페이지를 직접 읽어  3) 원문에 있는 사실만으로
카드·쇼츠 주제 파일(JSON)을 쓰고  4) 대본의 모든 숫자가 원문에 있는지 검사합니다.
검사에 실패한 주제는 만들지 않습니다. 자동 게시는 하지 않습니다."""
import sys, os, re, json, html, urllib.request, urllib.error, urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime, timezone, timedelta

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'app'))
OUTDIR = HERE / 'today'
USED = HERE / 'used_articles.json'
LIST_FILE = HERE / '기사목록.txt'          # 선택: 직접 고른 공식 기사 주소(한 줄에 하나)
KST = timezone(timedelta(hours=9))
WANT = 3
MODELS = ['gpt-5-mini', 'gpt-4.1-mini', 'gpt-4o-mini']
OFFICIAL = ('korea.kr', 'go.kr')


# ---------------------------------------------------------------- OpenAI
def find_key():
    from lifemoney.openai_tts import find_key as fk
    return fk(HERE)

def model_list():
    f = HERE / 'openai_model.txt'
    if f.is_file():
        v = f.read_text(encoding='utf-8-sig').strip().splitlines()
        if v and v[0].strip():
            return [v[0].strip()]
    return MODELS

def call_openai(key, model, prompt, tools=None, json_mode=False, timeout=240):
    body = {'model': model, 'input': prompt}
    if tools:
        body['tools'] = tools
    if json_mode:
        body['text'] = {'format': {'type': 'json_object'}}
    req = urllib.request.Request('https://api.openai.com/v1/responses', data=json.dumps(body).encode('utf-8'),
                                 method='POST', headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        msg = ''
        try:
            msg = json.loads(e.read().decode('utf-8', 'replace')).get('error', {}).get('message', '')
        except Exception:
            pass
        raise RuntimeError('HTTP %s %s' % (e.code, msg[:200])) from None
    except urllib.error.URLError as e:
        raise RuntimeError('인터넷 연결 실패: ' + str(e.reason)[:100]) from None
    text = ''
    for item in data.get('output', []):
        if item.get('type') == 'message':
            for c in item.get('content', []):
                if c.get('type') == 'output_text':
                    text += c.get('text', '')
    return text

_GOOD = [None]


def discover_models(key):
    """계정에서 실제로 쓸 수 있는 글쓰기 모델을 찾습니다(최신 mini 계열 우선)."""
    req = urllib.request.Request('https://api.openai.com/v1/models', headers={'Authorization': 'Bearer ' + key})
    with urllib.request.urlopen(req, timeout=60) as r:
        ids = [m.get('id', '') for m in json.loads(r.read().decode('utf-8')).get('data', [])]
    bad = ('audio', 'image', 'tts', 'transcribe', 'realtime', 'search', 'embedding', 'instruct', 'codex', 'moderation', 'whisper', 'dall', 'preview', 'chat-latest', 'flare', 'sunburst')
    ok = [i for i in ids if i.startswith('gpt-') and 'mini' in i and not any(b in i for b in bad) and not re.search(r'\d{4}-\d\d-\d\d', i)]
    ver = lambda i: [int(x) for x in re.findall(r'\d+', i)]
    return sorted(ok, key=ver, reverse=True)[:4]


def ask(key, prompt, tools=None, json_mode=False):
    last = None
    tried = []
    order = ([_GOOD[0]] if _GOOD[0] else []) + [m for m in model_list() if m != _GOOD[0]]
    for attempt in (0, 1):
        for m in order:
            if m in tried: continue
            tried.append(m)
            try:
                out = call_openai(key, m, prompt, tools, json_mode)
                if _GOOD[0] != m: print('  (사용 모델: %s)' % m)
                _GOOD[0] = m
                return out
            except RuntimeError as e:
                last = e
                s = str(e)
                print('  (모델 %s 실패: %s)' % (m, s[:160]))
                if 'HTTP 404' in s or 'model' in s.lower() or 'HTTP 400' in s:
                    continue
                raise
        if attempt == 0:
            try:
                order = discover_models(key)
                if order: print('  (쓸 수 있는 모델을 새로 찾았습니다: %s)' % ', '.join(order))
            except Exception:
                break
    raise last


def parse_json(text):
    text = text.strip()
    m = re.search(r'\{.*\}', text, re.S)
    if not m:
        raise ValueError('JSON 을 찾지 못했습니다.')
    return json.loads(m.group(0))


# ---------------------------------------------------------------- 후보 찾기
def host_ok(url):
    h = urllib.parse.urlparse(url).hostname or ''
    return any(h == d or h.endswith('.' + d) for d in OFFICIAL)

def used_urls():
    try:
        return set(json.loads(USED.read_text(encoding='utf-8')))
    except Exception:
        return set()

def mark_used(url):
    s = used_urls(); s.add(url)
    USED.write_text(json.dumps(sorted(s)[-400:], ensure_ascii=False), encoding='utf-8')

EVENT_TITLE = re.compile(r'점검|시찰|방문|간담회|기념|시상|협약|MOU|개최|출범|선포|세미나|포럼|공청회|워크숍|발대식|출정|현판|취임|준공|개관|성과 보고|예산안|예산 확정|역대 최대')
ACTION_WORDS = ('신청', '접수', '지원금', '지급', '환급', '감면', '공제', '마감', '기한', '과태료', '인상', '인하', '요금',
                '보험료', '수수료', '혜택', '대상자', '대상은', '지원 대상', '신청 방법', '신청 기간', '지원 내용', '시행', '개정', '변경', '부터 시행', '부터 적용', '까지 신청', '바우처', '할인', '면제', '급여', '수당',
                '검진', '접종', '무료', '연장', '확대', '피해', '사기', '주의', '예방', '금리', '대출', '이용 방법', '발급', '등록', '제출', '납부', '과세')


def action_score(text):
    return sum(text.count(w) for w in ACTION_WORDS)


BAD_URL = re.compile(r'(list|search|index|main|rss|sitemap)[^/]*\.do|/search|[?&](query|keyword|searchword|q)=|\.go\.kr/?$|korea\.kr/?$', re.I)


def good_item(i, seen):
    if not isinstance(i, dict): return False
    u = (i.get('url') or '').strip()
    if not u.startswith('http') or not host_ok(u) or BAD_URL.search(u) or u in seen: return False
    t = i.get('title') or ''
    if '정부 부처' in t and '지원금' in t and '환급' in t: return False   # 검색어를 제목으로 적은 항목
    return True


def discover(key):
    if LIST_FILE.is_file():
        urls = [l.strip() for l in LIST_FILE.read_text(encoding='utf-8-sig').splitlines() if l.strip().startswith('http')]
        if urls:
            print('기사목록.txt 의 주소를 씁니다:', len(urls), '개')
            return [{'title': '', 'url': u} for u in urls]
    today = datetime.now(KST).strftime('%Y년 %m월 %d일 (%a)')
    cats = ['지원금·환급·바우처·장려금·수당', '세금·연말정산·연금·건강보험·4대보험', '요금·물가·교통·통신·에너지 요금',
            '주거·전월세·청약·대출 제도', '안전수칙·리콜·재난·한파·식품·의약품', '교육비·돌봄·청년·노인·장애인 지원',
            '일자리·최저임금·실업급여·근로자 권리·고용지원', '보이스피싱·금융사기·소비자 피해·카드·대출 금리·금융 혜택',
            '건강검진·예방접종·의료비 지원·약·건강 주의', '자동차·운전면허·과태료·자동차세·통행료·교통 단속',
            '소상공인·자영업·농어민 지원·정책자금', '문화·여행·체육 바우처·할인·무료 이용 혜택']
    tools_try = [[{'type': 'web_search', 'filters': {'allowed_domains': ['korea.kr', 'go.kr']}}],
                 [{'type': 'web_search_preview'}]]
    seen = set(used_urls())
    found, urls, last = [], set(), None
    for w in ('최근 3일 이내', '최근 7일 이내'):
        for cat in cats:
            prompt = (
                '오늘은 %s(한국 시간)입니다. 웹 검색으로 대한민국 정부 부처·기관이 %s에 발표한 공식 보도자료·정책뉴스 중 "%s" 분야에서, '
                '일반 국민이 직접 받거나 신청하거나 내야 하거나 조심해야 하는 내용이 본문에 구체적으로 적힌 글을 최대 3개 찾아 주세요. '
                '기관장의 점검·시찰·방문, 예산 규모만 알리는 글, 행사·시상·간담회·협약, 기업 투자·산업 육성, 연구·시범사업 계획, 통계 홍보, 정치·연예·스포츠는 제외합니다. '
                '각 항목의 url 은 기사 한 건의 본문 페이지 주소여야 합니다. 검색 결과, 목록, 메인 페이지 주소는 안 됩니다. title 은 기사의 실제 제목을 그대로 적습니다. '
                '출처는 korea.kr 이나 .go.kr 공식 사이트 페이지여야 합니다. 이미 쓴 주소는 제외: %s\n'
                '반드시 아래 JSON 한 개만 출력하세요. 적합한 글이 없으면 items 를 빈 배열로 둡니다.\n'
                '{"items":[{"title":"기사 제목","url":"공식 기사 페이지 주소","agency":"부처 이름","date":"YYYY-MM-DD","why":"국민에게 중요한 이유 한 줄"}]}'
                % (today, w, cat, ', '.join(sorted(seen)[-20:]) or '없음'))
            for tools in tools_try:
                try:
                    data = parse_json(ask(key, prompt, tools=tools))
                    got = [i for i in data.get('items', []) if good_item(i, seen)]
                    for i in got:
                        if i['url'] not in urls:
                            urls.add(i['url']); found.append(i)
                    break
                except Exception as e:
                    last = e
            print('   [%s] 현재 후보 %d개' % (cat.split('·')[0], len(found)))
            if len(found) >= 12: break
        if len(found) >= 8: break
        print('   후보가 %d개뿐이라 기간을 넓혀 다시 찾습니다.' % len(found))
    if found:
        return found
    raise RuntimeError('기사 후보를 찾지 못했습니다: %s' % (last or '결과 없음'))


# ---------------------------------------------------------------- 원문 읽기
class _Text(HTMLParser):
    SKIP = {'script', 'style', 'noscript', 'nav', 'header', 'footer', 'aside', 'form'}
    def __init__(self):
        super().__init__(); self.buf = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP: self.skip += 1
        if tag in ('p', 'br', 'li', 'div', 'tr', 'h1', 'h2', 'h3'): self.buf.append('\n')
    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip: self.skip -= 1
    def handle_data(self, d):
        if not self.skip: self.buf.append(d)

SKIP_LINE = re.compile(r'첨부|hwpx|\.pdf|다운로드|바로보기|미리보기|열람|공유|인쇄|목록|이전글|다음글|저작권|담당부서|문의|개인정보|사이트맵|Copyright', re.I)

def body_length(text):
    return sum(len(l) for l in text.split('\n') if len(l) > 25 and not SKIP_LINE.search(l))


def decode_page(raw, header_charset):
    cands = []
    if header_charset: cands.append(header_charset)
    m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:4000])
    if m: cands.append(m.group(1).decode('ascii', 'ignore'))
    cands += ['utf-8', 'cp949']
    for enc in cands:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode('utf-8', 'replace')


def strip_tags(s):
    s = re.sub(r'(?is)<(script|style|noscript|nav|header|footer|aside|form).*?</\1>', ' ', s)
    s = re.sub(r'(?i)</?(p|br|li|div|tr|h[1-6])[^>]*>', '\n', s)
    return re.sub(r'<[^>]+>', ' ', s)


def fetch_text(url, limit=16000):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) HotInfoCheck/1.0',
                                               'Accept-Language': 'ko-KR,ko;q=0.9'})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        ctype = (r.headers.get_content_type() or '').lower()
        enc = r.headers.get_content_charset()
    if ctype and not (ctype.startswith('text/') or 'html' in ctype or 'xml' in ctype):
        raise ValueError('웹페이지가 아니라 문서 파일(%s)입니다' % ctype)
    if raw[:4] in (b'%PDF', b'PK\x03\x04', b'\xd0\xcf\x11\xe0'):
        raise ValueError('웹페이지가 아니라 문서 파일입니다')
    s = decode_page(raw, enc)
    try:
        p = _Text(); p.feed(s); p.close()
        t = ''.join(p.buf)
    except Exception:
        t = strip_tags(s)
    if len(t.strip()) < 300:
        alt = strip_tags(s)
        if len(alt.strip()) > len(t.strip()): t = alt
    t = html.unescape(t)
    t = re.sub(r'[ \t\u00a0]+', ' ', t)
    t = re.sub(r'\n\s*\n+', '\n', t).strip()
    return t[:limit]


# ---------------------------------------------------------------- 숫자 검사
NUM = re.compile(r'\d[\d,]*(?:\.\d+)?')

def norm(n):
    n = n.replace(',', '')
    if '.' in n:
        n = n.rstrip('0').rstrip('.')
    return n.lstrip('0') or '0'

def article_numbers(text):
    nums = {norm(x) for x in NUM.findall(text)}
    for m in re.finditer(r'(\d+)\s*만\s*(\d[\d,]*)?', text):      # "1만 320원" -> 10320
        base = int(m.group(1)) * 10000 + (int(m.group(2).replace(',', '')) if m.group(2) else 0)
        nums.add(str(base))
    for m in re.finditer(r'(\d+)\s*억\s*(\d+)?\s*만?', text):
        nums.add(str(int(m.group(1)) * 100000000))
    return nums

def strings_of(obj, skip=('url', 'id', 'checked_at', 'sources', 'footer_sources', 'role', 'kind')):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip: continue
            out += strings_of(v, skip)
    elif isinstance(obj, list):
        for v in obj: out += strings_of(v, skip)
    elif isinstance(obj, str):
        out.append(obj)
    return out

UNIT = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s?(시간|개월|가구|번|회|명|건|곳|개|원|%|퍼센트|세|대|km|㎞|kg|일|년|월|분|초|배|위)')

YEARS_OK = {str(datetime.now(KST).year + d) for d in (-1, 0, 1)}


def check_numbers(brief, article):
    have = article_numbers(article)
    pairs = {(norm(n), u) for n, u in UNIT.findall(article)}
    pairs |= {(a, '%') for a, b in pairs if b == '퍼센트'} | {(a, '퍼센트') for a, b in pairs if b == '%'}
    for a, b2, u in re.findall(r'(\d[\d,]*)\s?[~∼\-–]\s?(\d[\d,]*)\s?(시간|개월|가구|번|회|명|건|곳|개|원|%|퍼센트|세|대|일|년|월|분)', article):
        pairs.add((norm(a), u)); pairs.add((norm(b2), u))
    bad = []
    STRICT = ('원', '%', '퍼센트', '명', '가구', '건', '개월', '시간', '회')
    for s in strings_of({k: brief[k] for k in ('topic', 'cover', 'sections', 'shorts', 'post') if k in brief}):
        for n, u in UNIT.findall(s):
            if u not in STRICT: continue
            v = norm(n)
            if v in have and v.isdigit() and int(v) > 10 and (v, u) not in pairs and u not in ('일', '월', '년'):
                bad.append('%s%s(원문에는 이 숫자 뒤에 "%s"가 없습니다)' % (n, u, u))
    for s in strings_of({k: brief[k] for k in ('topic', 'cover', 'sections', 'shorts', 'post') if k in brief}):
        for n in NUM.findall(s):
            v = norm(n)
            if v in have: continue
            if v.isdigit() and 0 <= int(v) <= 10: continue         # 1~10 은 "3가지"처럼 쓰일 수 있어 허용
            if v in YEARS_OK: continue                              # 올해·내년 표기는 허용
            bad.append(n)
    return sorted(set(bad))

REL_TIME = re.compile(r'올해|내년|작년|금년|명년|내후년|재작년|지난해|이번\s?(?:주|달)|다음\s?(?:주|달)|지난\s?(?:주|달)|이달|금주|오늘|내일(?!배움)|어제|모레')

def check_relative(brief):
    # 글은 만든 다음 날 이후에 올라가므로 '내년·오늘·내일' 같은 표현은 올라가는 날에는 틀린 말이 될 수 있습니다.
    found = set()
    for s in strings_of({k: brief[k] for k in ('topic', 'cover', 'sections', 'shorts', 'post') if k in brief}):
        found.update(REL_TIME.findall(s))
    return sorted(found)

def _hd(i):
    if isinstance(i, dict):
        h = next((str(i[k]) for k in ('h', 'title', 'head', 'name', 'label', 'step', 'text') if i.get(k)), '')
        d = next((str(i[k]) for k in ('d', 'desc', 'detail', 'description', 'body', 'sub') if i.get(k)), '')
        return {'h': h, 'd': d} if h else None
    if isinstance(i, (list, tuple)) and i:
        return {'h': str(i[0]), 'd': str(i[1]) if len(i) > 1 else ''}
    if isinstance(i, str) and i.strip():
        for sep in (': ', ' - ', ' – ', '：'):
            if sep in i:
                a, b2 = i.split(sep, 1); return {'h': a.strip(), 'd': b2.strip()}
        return {'h': i.strip(), 'd': ''}
    return None


def repair(b):
    """AI 가 자주 틀리는 형식을 프로그램이 직접 고칩니다(내용은 바꾸지 않습니다)."""
    sid0 = ((b.get('sources') or [{}])[0] or {}).get('id') or 'SRC'
    for sec in b.get('sections') or []:
        fixed = []
        for i in sec.get('items') or []:
            if isinstance(i, str) and i.strip():
                x = _hd(i); i = {'heading': x['h'], 'detail': x['d']}
            if isinstance(i, dict):
                i.setdefault('sources', [sid0]); fixed.append(i)
        sec['items'] = fixed
    sh = [x for x in (b.get('shorts') or []) if isinstance(x, dict)]
    warned = False; keep = []
    for sc in sh:
        if sc.get('kind') == 'warn':
            if warned: continue
            warned = True
        keep.append(sc)
    for sc in keep:
        k = sc.get('kind')
        if k in ('list', 'steps'):
            items = sc.get('items') or []
            steps = sc.get('steps') or []
            src = steps if k == 'steps' and steps else (items or steps)
            fixed = [x for x in (_hd(i) for i in src) if x]
            if k == 'steps': sc['steps'] = fixed
            else: sc['items'] = fixed
            if not sc.get('title'):
                sc['title'] = str(sc.get('tag') or sc.get('big') or '')[:20] or (fixed[0]['h'][:20] if fixed else '')
        if k == 'compare':
            for c in sc.get('cols') or []:
                if isinstance(c, dict):
                    c['rows'] = [list(r)[:2] if isinstance(r, (list, tuple)) and len(r) >= 2 else
                                 ([r['label'] if 'label' in r else r.get('h', ''), r.get('value', r.get('d', ''))] if isinstance(r, dict) else r)
                                 for r in c.get('rows') or []]
    b['shorts'] = keep
    return b


def check_structure(b):
    for k in ('id', 'topic', 'sources', 'cover', 'sections', 'post', 'shorts'):
        if k not in b: raise ValueError('필수 항목 누락: ' + k)
    if len(b['sections']) != 4: raise ValueError('sections 는 정확히 4개여야 합니다.')
    ids = {s['id'] for s in b['sources']}
    for sec in b['sections']:
        if not 2 <= len(sec['items']) <= 3: raise ValueError('items 는 2~3개여야 합니다.')
        for it in sec['items']:
            for sid in it['sources']:
                if sid not in ids: raise ValueError('없는 출처 id: ' + sid)
    kinds = [s['kind'] for s in b['shorts']]
    if not 7 <= len(kinds) <= 9: raise ValueError('shorts 장면은 7~9개여야 합니다.')
    if kinds[0] != 'hook' or kinds[-1] != 'cta': raise ValueError('shorts 는 hook 으로 시작하고 cta 로 끝나야 합니다.')
    for s in b['shorts']:
        if s['kind'] not in ('hook', 'number', 'list', 'compare', 'steps', 'warn', 'cta'): raise ValueError('장면 종류 오류: ' + s['kind'])
        if not s.get('speak'): raise ValueError('speak 누락')
        k = s['kind']
        if k in ('hook', 'warn', 'cta') and not s.get('title'): raise ValueError(k + ' 장면에 title 이 없습니다.')
        if k == 'number' and not (s.get('big') and s.get('title')): raise ValueError('number 장면에는 title 과 big(큰 숫자/문구)이 꼭 필요합니다.')
        if k == 'list':
            if not s.get('title') or not s.get('items'): raise ValueError('list 장면에는 title 과 items 가 필요합니다.')
            if not all(isinstance(i, dict) and i.get('h') for i in s['items']): raise ValueError('list items 는 {"h":..,"d":..} 형태여야 합니다.')
        if k == 'steps':
            if not s.get('title') or not s.get('steps'): raise ValueError('steps 장면에는 title 과 steps 가 필요합니다.')
            if not all(isinstance(i, dict) and i.get('h') for i in s['steps']): raise ValueError('steps 는 {"h":..,"d":..} 형태여야 합니다.')
        if k == 'compare':
            cols = s.get('cols')
            if not s.get('title') or not isinstance(cols, list) or len(cols) < 2: raise ValueError('compare 장면에는 title 과 cols(2개 이상)가 필요합니다.')
            for c in cols:
                if not c.get('head') or not c.get('rows') or not all(isinstance(r, (list, tuple)) and len(r) == 2 for r in c['rows']):
                    raise ValueError('compare cols 는 {"head":..,"rows":[[라벨,값],..]} 형태여야 합니다.')
    if sum(1 for s in b['shorts'] if s['kind'] == 'warn') > 1: raise ValueError('warn 장면은 한 번만 쓰세요.')
    vague = ('핵심 포인트', '주요 내용', '관련 숫자', '세부 내용', '추가 정보')
    for s in b['shorts']:
        heads = [s.get('title', '')] + [i.get('h', '') for i in (s.get('items') or [])]
        if s['kind'] in ('list', 'steps', 'number', 'compare') and any(v in h for h in heads for v in vague):
            raise ValueError('막연한 제목(핵심 포인트·주요 내용·관련 숫자 등)을 쓰지 말고 구체적인 사실로 쓰세요.')
    for sec in b['sections']:
        for it in sec['items']:
            if '원문에서 확인' in str(it.get('h', '')) + str(it.get('d', '')):
                raise ValueError('카드 항목에 "원문에서 확인하세요" 같은 빈 문구를 쓰지 말고 본문의 구체적인 사실로 채우세요.')
    for sec in b['sections']:
        for it in sec['items']:
            if any(v in str(it.get('h', '')) for v in vague):
                raise ValueError('카드 항목 제목이 막연합니다. 구체적인 사실로 쓰세요.')
    bad_words = ('hwpx', 'pdf', '첨부', '게시일', '자료 출처')
    for s in b['shorts']:
        blob = ' '.join(str(s.get(k, '')) for k in ('title', 'tag', 'sub', 'speak', 'big'))
        if any(w in blob.lower() for w in bad_words):
            raise ValueError('첨부파일·게시일·출처에 대한 장면은 만들지 마세요. 본문의 실제 내용으로 다시 쓰세요.')
    total = sum(len(s['speak']) for s in b['shorts'])
    if total > 760: raise ValueError('대본이 너무 깁니다(%d자). 700자 이하로 줄이세요.' % total)


# ---------------------------------------------------------------- 주제 파일 쓰기
def example_json():
    p = HERE / '주제' / 'minwage.json'
    if p.is_file():
        t = p.read_text(encoding='utf-8')
        # 예시 글은 2026년 기준으로 쓰여 있어, 모델이 '올해·내년' 말투를 따라 하지 않도록 연도 숫자로 바꿔서 보여 줍니다.
        for a, b2 in (('올해(2026)', '2026년'), ('내년(2027)', '2027년'), ('내년도', '2027년도'), ('올해', '2026년'), ('내년', '2027년'), ('작년', '2025년'), ('지난해', '2025년')):
            t = t.replace(a, b2)
        return t
    return '{}'

def write_brief(key, item, article, n):
    today = datetime.now(KST).strftime('%Y-%m-%d')
    pub = (datetime.now(KST) + timedelta(hours=10)).strftime('%Y-%m-%d')     # 가장 빠른 게시 예정일
    base = (
        '당신은 한국 생활정보 뉴스 채널 "핫정보 체크"의 작가입니다. 아래 [원문]에 적힌 사실만으로 인스타 카드뉴스(4개 섹션)와 '
        '유튜브 쇼츠 대본(8장면)을 JSON 하나로 쓰세요.\n'
        '절대 규칙:\n'
        '1. [원문]에 없는 사실·숫자·날짜·전망·조언을 쓰지 않습니다. 숫자와 날짜는 원문 표기 그대로(예: 10,700원, 12월 18일) 씁니다. 계산하거나 합치거나 반올림하지 않습니다.\n'
        '2. 제목은 시선을 끌되 과장이나 거짓이 없어야 합니다. 대상과 조건이 갈리면 "원문에서 확인하세요" 장면(warn)을 넣습니다.\n'
        '3. shorts 는 hook 으로 시작해 cta 로 끝나는 7~9장면. kind 는 hook/number/list/compare/steps/warn/cta 중에서 내용에 맞게 다양하게 섞습니다. 각 speak 는 한 장면에 40~100자, 전체 700자 이하, 말하듯 짧은 문장입니다.\n'
        '3-1. list 장면의 items 와 steps 장면의 steps 는 반드시 [{"h":"짧은 제목","d":"한 줄 설명"}] 형태의 객체 배열이고, warn 장면은 전체에서 한 번만 씁니다.\n'
        '4. sections 는 정확히 4개, 각 items 2~3개. role 은 checklist. 각 item 의 sources 는 [원문 출처 id] 하나로 채웁니다.\n'
        '4-1. 첨부파일, 파일 형식(hwpx, pdf), 게시일, 자료 출처, 보도자료 자체에 대한 장면이나 항목은 만들지 않습니다. 본문에 나온 실제 내용(누가·무엇을·얼마나·언제부터·어떻게)만 씁니다. 본문에 그런 내용이 부족하거나, 일반 국민이 받거나 신청하거나 대비할 수 있는 내용이 없는 글(행사·성과 홍보·계획 발표)이면 JSON 대신 {"error":"본문 부족"} 만 출력합니다.\n'
        '4-2. "세부 내용은 원문에서 확인" 같은 빈 장면은 warn 한 장면에만 한 번 씁니다. "핵심 포인트", "주요 내용", "관련 숫자" 같은 막연한 제목 대신 본문의 구체적인 사실(대상, 금액, 기간, 방법, 시기)을 제목과 항목에 직접 씁니다. 기사 제목의 비유나 슬로건 표현은 사실처럼 쓰지 않습니다.\n'
        '5. 첫 장면 hook 과 카드 표지 제목은 "독자가 받는 것·내야 하는 것·지켜야 하는 날짜" 중 하나를 첫 줄에 직접 씁니다(예: "1월 1일부터 달라지는 것", "신청 마감 12월 31일", "60세 이상이면 받을 수 있는 지원"). 기관장 이름이나 "현장에 게시된 것" 같은 모호한 표현으로 시작하지 않습니다.\n'
        '6. 아래 [형식 예시]와 같은 키 구조를 그대로 따릅니다(sources, cover, sections, post, shorts). id 는 "HOT-%s-%d", sources 는 [{"id":"SRC","name":"기관명 보도자료(날짜)","checked_at":"%s","url":"%s"}] 한 개.\n'
        '7. 최상위에 "illustration":{"cover":"...","closing":"..."} 를 영어로 추가합니다. 카드 표지와 마지막 장에 쓸 그림 설명이며, '
        '한국의 평범한 사람이나 주제를 상징하는 물건(서류, 달력, 돈, 스마트폰, 눈, 난방 등)을 부드럽고 친근하게 묘사합니다. '
        '글자·숫자·로고·실존 인물·기존 캐릭터는 넣지 않습니다. closing 은 사람 없이 물건만 묘사합니다.\n'
        '8. 이 글은 %s 이후에 게시됩니다(게시 예정일). "올해·내년·작년·금년·오늘·내일·어제·이번 주·이번 달·다음 달" 같은 상대적 시간 표현은 쓰지 않고 연도와 날짜를 숫자로 씁니다(예: "2027년 1월 1일부터"). '
        '원문의 "내년·올해"는 원문 작성일의 연도를 기준으로 연도 숫자로 바꿔 쓰되, 원문에 없는 날짜를 새로 만들지는 않습니다.\n'
        '8-1. 원문이 알리는 신청·접수·납부·시행의 기한(마감일)이 게시 예정일보다 앞서 이미 끝났다면, 독자가 할 수 있는 일이 없는 글이므로 JSON 대신 {"error":"기한 지남"} 만 출력합니다. 기한이 게시 예정일과 같거나 이후일 때만 만듭니다.\n'
        '출력은 JSON 한 개만, 설명 없이.\n\n[형식 예시]\n%s\n\n[원문 주소] %s\n[원문 제목] %s\n[원문]\n%s\n'
    ) % (today.replace('-', ''), n, today, item['url'], pub, example_json(), item['url'], item.get('title', ''), article)
    feedback = ''
    for attempt in range(3):
        text = ask(key, base + feedback, json_mode=True)
        try:
            b = parse_json(text)
            if b.get('error'):
                print('   건너뜁니다: %s' % str(b.get('error'))[:40]); return None
            b['sources'] = [{'id': 'SRC', 'name': (b.get('sources') or [{}])[0].get('name') or '정부 공식 자료',
                             'checked_at': today, 'url': item['url']}]
            for sec in b['sections']:
                for it in sec['items']:
                    it['sources'] = ['SRC']
                sec['footer_sources'] = ['SRC']
            if isinstance(b.get('post'), dict) and b['post'].get('tags'):
                b['post']['tags'] = ' '.join('#' + t.lstrip('#') for t in b['post']['tags'].split())
            b['id'] = 'HOT-%s-%d' % (today.replace('-', ''), n)
            repair(b)
            check_structure(b)
            bad = check_numbers(b, article)
            if bad:
                raise ValueError('원문에 없는 숫자가 있습니다: ' + ', '.join(bad))
            rel = check_relative(b)
            if rel:
                raise ValueError('상대적 시간 표현(%s)을 쓰지 마세요. 연도와 날짜를 숫자로 쓰세요(예: 2027년 1월 1일). 원문의 내년·올해는 원문 작성일의 연도 숫자로 바꿔 쓰세요.' % ', '.join(rel))
            return b
        except Exception as e:
            print('   (다시 쓰는 중: %s)' % str(e)[:120])
            print('     [진단] 응답 앞부분:', text.replace('\n', ' ')[:300])
            feedback = '\n\n[이전 시도의 오류] %s\n이 오류를 고쳐서 JSON 을 다시 출력하세요.' % str(e)
    return None


def main():
    key = find_key()
    if not key:
        print('OpenAI 키가 없습니다. 키등록.bat 을 먼저 실행하세요.'); return 1
    import shutil
    shutil.rmtree(OUTDIR, ignore_errors=True); OUTDIR.mkdir(exist_ok=True)
    print('1/3 오늘 나온 공식 기사 후보를 찾는 중... (1~2분)')
    try:
        cands = discover(key)
    except Exception as e:
        print('실패:', e)
        print('기사목록.txt 에 공식 기사 주소를 한 줄에 하나씩 적어 두고 다시 실행하면 그 주소로 만듭니다.')
        return 2
    done = 0; log = []
    seen = used_urls()
    print('2/3 후보 %d개 중 원문을 읽고 주제를 만듭니다.' % len(cands))
    thin = []; retry_thin = []
    queue = list(cands)
    while queue or (thin and done < WANT and not retry_thin):
        if not queue:
            retry_thin = list(thin); queue = list(thin); thin = []
            print('본문이 긴 기사가 모자라, 짧은 기사도 확인합니다.')
        it = queue.pop(0)
        if done >= WANT: break
        url = it['url']
        if url in seen:
            continue
        print('-', (it.get('title') or url)[:60])
        event = bool(EVENT_TITLE.search(it.get('title') or ''))
        try:
            article = fetch_text(url)
        except Exception as e:
            print('   원문을 읽지 못해 건너뜁니다:', str(e)[:80], '|', url[:140]); continue
        if len(article) < 500:
            print('   원문 글이 너무 짧아 건너뜁니다.'); continue
        if body_length(article) < 1200 and it not in retry_thin:
            print('   본문이 짧아(첨부파일에 내용이 있는 기사) 다른 기사를 먼저 찾습니다.'); thin.append(it); continue
        sc = action_score(article)
        if event and sc < 6:
            print('   행사·점검 성격이고 국민이 할 일이 부족해 건너뜁니다. (점수 %d)' % sc); continue
        if sc < 2:
            print('   받거나 신청하거나 지켜야 할 내용이 부족해 건너뜁니다. (점수 %d)' % sc); continue
        try:
            b = write_brief(key, it, article, done + 1)
        except Exception as e:
            print('   만들지 못했습니다:', str(e)[:120]); continue
        if not b:
            print('   숫자 검사를 통과하지 못해 건너뜁니다.'); continue
        done += 1
        (OUTDIR / ('auto%d.json' % done)).write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding='utf-8')
        (OUTDIR / ('auto%d_원문.txt' % done)).write_text(article, encoding='utf-8')
        mark_used(url)
        log.append('%d. %s\n   %s' % (done, b['topic'], url))
        print('   완료:', b['topic'])
    (OUTDIR / '확인용_목록.txt').write_text('\n'.join(log) + '\n', encoding='utf-8')
    print('3/3 주제 %d개를 만들었습니다.' % done)
    if done == 0:
        print('만들어진 주제가 없습니다. 위 메시지를 확인하세요.'); return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
