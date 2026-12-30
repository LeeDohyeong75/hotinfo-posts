"""Fail-closed local topic/issuer gates. Metadata is a lead, never factual evidence."""
import re
from urllib.parse import urlsplit,unquote

def family(topic):
 t=re.sub(r'\s+','',topic).lower()
 if any(w in t for w in ('전기요금','전기료','한전','한국전력')):return 'electricity'
 if any(w in t for w in ('통신비','통신요금','휴대폰요금','선택약정')):return 'telecom'
 if any(w in t for w in ('구독','자동결제','무료체험')):return 'subscription'
 return 'general'

def under(host,domain):return host==domain or host.endswith('.'+domain)

def issuer(topic,url):
 host=(urlsplit(url).hostname or '').lower();f=family(topic)
 public=host.endswith('.go.kr') or under(host,'gov.kr') or under(host,'korea.kr')
 if f=='electricity':
  if under(host,'kepco.co.kr'):return '한국전력'
  return ('정부·공공기관 ('+host+')') if public else None
 if f=='telecom':
  if under(host,'smartchoice.or.kr'):return '스마트초이스'
  return ('정부·공공기관 ('+host+')') if public else None
 if f=='subscription':
  if host=='support.google.com' and re.match(r'^/(googleplay|youtube|youtubemusic|youtubetv)/',urlsplit(url).path):return 'Google 공식 고객지원'
  if host=='support.apple.com':return 'Apple 공식 고객지원'
  return ('정부·공공기관 ('+host+')') if public else None
 if public:return '정부·공공기관 ('+host+')'
 for domain,terms,name in [('bok.or.kr',('금리','한국은행','통화','경제'),'한국은행'),('fss.or.kr',('금융','보험','대출','투자'),'금융감독원'),('kosis.kr',('통계','인구','고용'),'국가통계포털')]:
  if under(host,domain) and any(t in topic for t in terms):return name
 return None

def assess(topic,title,url):
 name=issuer(topic,url)
 if not name:return {'allowed':False,'reason':'주제에 적합한 공식기관 도메인이 아님'}
 title=re.sub(r'\s+','',title).lower()
 semantic_reason=None;review=False
 u=urlsplit(url);path=unquote(u.path+'?'+u.query).lower();f=family(topic)
 if re.search(r'광고|협찬|채용|입찰|직원모집',title):return {'allowed':False,'reason':'홍보·채용·입찰 문서'}
 if f=='electricity':
  title_ok=bool(re.search(r'전기요금|전기료|전력요금|(?:한전|한국전력).*(?:복지할인|요금할인|요금감면|에너지캐시백)',title))
  path_ok=bool(re.search(r'전기요금|전기료|electricity[-_/]?(?:bill|tariff)|(?:bill|tariff|welfare|discount|cashback)',path))
  # Narrow false-negative correction: KEPCO's short welfare-discount heading
  # needs both a specific topic title and an electricity/welfare URL hint.
  if not title_ok and under((u.hostname or '').lower(),'kepco.co.kr'):
   title_ok=bool(re.search(r'복지할인.*(?:대상|신청|조건|안내|제도|요금)',title) and path_ok)
  # KEPCO business taxonomy connects household categories with bill benefits.
  # This is discovery metadata only; never infer eligibility, amounts or currency.
  household=bool(re.search(r'대가족|다자녀|출산가구',title))
  bill_action=bool(re.search(r'요금.*(?:신청|할인|감면|경감)|(?:할인|감면|경감).*요금',title))
  competing=bool(re.search(r'수도|도시가스|통신|주차|철도|보육|입장료',title))
  if household and not title_ok and not competing:
   if under((u.hostname or '').lower(),'kepco.co.kr') and bill_action:
    title_ok=True
    semantic_reason='가구별 요금 혜택 업무 연결: 대가족·다자녀·출산가구 + 요금 신청/할인 + 담당기관 한국전력'
   else:
    review=True
  if competing and not re.search(r'전기요금|전기료|전력요금',title):title_ok=False;review=False
  # Path supports a title/issuer interpretation; it cannot establish facts.

  if re.search(r'전기차|충전요금',title) and not re.search(r'가정|주택|복지할인',title):title_ok=False
 elif f=='telecom':
  title_ok=bool(re.search(r'통신비|통신요금|휴대폰요금|선택약정|요금할인',title))
  path_ok=bool(re.search(r'telecom|mobile|discount|통신|약정',path))
 elif f=='subscription':
  title_ok=bool(re.search(r'구독|자동결제|무료체험|정기결제',title))
  path_ok=bool(re.search(r'subscription|billing|구독|결제',path))
 else:
  terms=[t for t in re.findall(r'[가-힣a-zA-Z0-9]{2,}',topic.lower()) if t not in ('대상','금액','신청','조건','절차','기준일','방법','확인','혜택','안내','공식','관련','지원')]
  hits=[t for t in terms if t in title]
  title_ok=len(set(hits))>=min(2,len(set(terms))) if terms else False
  path_ok=any(t in path for t in terms)
 if not title_ok:
  if review:return {'allowed':False,'review_required':True,'relevance_status':'REVIEW_REQUIRED',
    'reason':'검토 필요: 가구 지원 표현은 있으나 전기요금 업무 연결이 불명확 · 원문에서 요금 종류 확인 필요'}
  return {'allowed':False,'reason':'문서 제목의 주제 관련성 부족 · URL만으로 추천하지 않음'}
 main=u.path.lower() in ('','/','/index.html','/index.do','/main.do','/main','/home') and not u.query
 if main:return {'allowed':False,'reason':'메인 홈페이지 · 구체적인 안내문 근거 부족'}
 return {'allowed':True,'institution':name,'title_match':True,'path_match':path_ok,
         'relevance_status':'RELATED_CANDIDATE','review_required':False,
         'reason':(semantic_reason or '제목 주제 일치')+' · '+('URL 주제 단서 있음' if path_ok else 'URL 주제 단서 미확인')}

def search_plan(topic):
    """PILOT21_DISCOVERY_P1: bounded issuer queries; title/URL are leads, not evidence.

    Missing-field labels supplied by the evidence-gap workflow take priority.
    Never query more than three official-site searches per attempt.
    """
    from .search_response import dedupe_query
    base, _, extra = str(topic).partition(' | ')
    f = family(base)
    if f == 'electricity':
        # Order prioritizes currency/eligibility risks when no fields were specified.
        catalog = [
            ('기준일', '전기요금 복지할인 적용 기준일 시행 안내', 'site:kepco.co.kr'),
            ('절차', '한전ON 전기요금 복지할인 신청 방법', 'site:kepco.co.kr'),
            ('신청 조건', '전기요금 복지할인 신청 자격 요건', 'site:kepco.co.kr'),
            ('대상', '전기요금 복지할인 대상 가구', 'site:kepco.co.kr'),
            ('금액', '전기요금 복지할인 할인 금액 한도', 'site:kepco.co.kr'),
        ]
        # Prefer explicit gap labels over broad words such as '방법' in a topic title.
        selected = [entry for entry in catalog if entry[0] in base]
        if not selected:
            selected = [catalog[0], catalog[1], catalog[3]]
        if len(selected) < 3:
            for entry in catalog:
                if entry not in selected:
                    selected.append(entry)
                if len(selected) >= 3:
                    break
        selected = selected[:3]
        # Include one government-site cross-check, where possible. Still link-only.
        plan = []
        for index, (field, phrase, site) in enumerate(selected):
            domain = 'site:go.kr' if index == 2 else site
            plan.append((dedupe_query(phrase + ' ' + extra), domain))
        return plan
    if f == 'telecom':
        return [(dedupe_query(base+' '+extra), 'site:smartchoice.or.kr'),
                (dedupe_query(base+' '+extra), 'site:go.kr')]
    if f == 'subscription':
        return [(dedupe_query(base+' '+extra), 'site:go.kr'),
                (dedupe_query(base+' '+extra), 'site:support.google.com'),
                (dedupe_query(base+' '+extra), 'site:support.apple.com')]
    domains = ['site:go.kr', 'site:korea.kr']
    for domain in ('bok.or.kr', 'fss.or.kr', 'kosis.kr'):
        if issuer(base, 'https://'+domain+'/'):
            domains.insert(0, 'site:'+domain)
    query = dedupe_query(base+' '+extra)
    return [(query, d) for d in domains[:3]]
