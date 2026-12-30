"""Response content quality is independent of HTTP status; no search hits are facts."""
import re
from urllib.parse import urlencode,urlsplit
from .search_policy import family,assess

def dedupe_query(text):
 text=re.sub(r'전기\s+요금','전기요금',str(text))
 words=re.findall(r'[가-힣A-Za-z0-9_.:-]+',text)
 seen=set();out=[]
 for word in words:
  if word.lower() not in seen:out.append(word);seen.add(word.lower())
 return ' '.join(out)

def title_related(topic,title):
 t=re.sub(r'\s+','',title).lower();f=family(topic)
 if f=='electricity':return bool(re.search(r'전기요금|전기료|전력요금|복지할인|한전.*캐시백',t))
 if f=='telecom':return bool(re.search(r'통신비|통신요금|휴대폰요금|선택약정',t))
 if f=='subscription':return bool(re.search(r'구독|자동결제|무료체험|정기결제',t))
 terms=[x for x in re.findall(r'[가-힣a-z0-9]{2,}',topic.lower()) if x not in ('대상','금액','신청','조건','절차','기준일','방법','확인','혜택','안내')]
 return bool(terms) and sum(x in t for x in set(terms))>=min(2,len(set(terms)))

def assess_response(topic,rows):
    """PILOT21_DISCOVERY_P1: success requires useful official search coverage.

    One official link buried in unrelated RSS items is not enough to stop searching.
    Every hit remains an unverified discovery pointer.
    """
    related = 0
    official_urls = set()
    from .fact_verification import validated_url
    for r in rows:
        title = r.get('title', '')
        matched = title_related(topic, title)
        try:
            url = validated_url(r.get('url',''), resolve_dns=False)
            assessment = assess(topic, title, url)
            if assessment['allowed']:
                official_urls.add(url)
            matched = matched or assessment['allowed'] or assessment.get('review_required', False)
        except (ValueError, TypeError):
            pass
        related += bool(matched)
    count = len(rows)
    official = len(official_urls)
    if count == 0:
        status = 'SEARCH_RESPONSE_EMPTY'
    elif related == 0:
        status = 'SEARCH_RESPONSE_IRRELEVANT'
    elif official == 0:
        status = 'SEARCH_RESPONSE_NO_OFFICIAL_MATCH'
    elif count >= 5 and official == 1 and related <= 2:
        status = 'SEARCH_RESPONSE_LOW_SIGNAL'
    else:
        status = 'SEARCH_RESPONSE_RELEVANT'
    return {'content_status': status,
            'topic_related_count': related,
            'topic_unrelated_count': count-related,
            'official_match_count': official,
            'content_valid': status == 'SEARCH_RESPONSE_RELEVANT',
            'search_hits_are_not_evidence': True}

def simple_retry(topic):
    """PILOT21_DISCOVERY_P1: preserve evidence-gap intent in a simplified retry."""
    base, _, extra = str(topic).partition(' | ')
    if family(base) == 'electricity':
        if '기준일' in base or '시행일' in base:
            phrase = '전기요금 복지할인 적용 기준일'
        elif '절차' in base or '신청 방법' in base:
            phrase = '전기요금 복지할인 신청 방법'
        elif '신청 조건' in base or '자격' in base:
            phrase = '전기요금 복지할인 신청 자격'
        elif '대상' in base:
            phrase = '전기요금 복지할인 대상'
        elif '금액' in base or '할인한도' in base:
            phrase = '전기요금 복지할인 할인한도'
        else:
            phrase = '전기요금 복지할인'
    else:
        phrase = base
    return dedupe_query(phrase+' '+extra)

def browser_fallback(topic):
 q=dedupe_query(simple_retry(topic))
 if family(topic)=='electricity':q+=' site:kepco.co.kr'
 else:q+=' site:go.kr'
 return {'engine':'Google (사용자 브라우저)','query':q,
         'url':'https://www.google.com/search?'+urlencode({'q':q}),
         'status':'USER_ACTION_REQUIRED','automatic_collection':False,
         'reason':'다른 무료 검색을 브라우저에서 확인하고 공식 문서 URL을 직접 선택하세요.'}
