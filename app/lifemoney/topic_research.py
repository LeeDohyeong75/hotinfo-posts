"""Pilot 19 — explicit-consent official-source intake and extractive editorial review.

This is a source READER, not an internet search engine, autonomous researcher,
LLM, truth checker or publisher. Every URL is shown and approved before fetching.
Candidates are exact, short source phrases (with parent text and snapshot SHA).
Only human-selected items become a REVIEW_REQUIRED editorial brief.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import re
from urllib.parse import urlsplit

from .fact_verification import validated_url, fetch_official_page
from .source_value import actionable_score, canon
from .action_composer import extract_action_excerpts
from .brief_builder import build_pack_from_brief
from .evidence_studio import validate_pack

MAX_OFFICIAL_URLS = 3
MAX_PER_SOURCE = 10
MAX_REVIEW_CANDIDATES = 10  # Review display only; does not approve cards.
MAX_ITEMS = 20  # cover + 5 information cards, each with 1..4 entries

# Manually reviewed STARTING URLs (not a live search or automatic verification).
# The user can replace every URL before network access.
STARTING_SOURCES = {
    '통신비': (
        ('스마트초이스 · 선택약정', 'https://www.smartchoice.or.kr/smc/service/danpageNew.do'),
        ('스마트초이스 · 요금할인 대상조회', 'https://www.smartchoice.or.kr/smc/mobile/find_discount.do'),
        ('스마트초이스 · 할인 비교', 'https://www.smartchoice.or.kr/smc/service/danpageNew2.do'),
    ),
    '정기결제': (
        ('한국소비자원 · 무료 체험', 'https://www.kca.go.kr/home/sub.do?menukey=4005&mode=view&no=1003905182'),
        ('Google · 구독 취소', 'https://support.google.com/googleplay/answer/7018481?hl=ko'),
        ('Apple · 구독 취소', 'https://support.apple.com/ko-kr/118428'),
    ),
}

NOISE = re.compile(r'개인정보처리방침|저작권|전체메뉴|사이트맵|로그인|회원가입|주소복사|고객만족도|찾아오시는 길')
STAT_ONLY = re.compile(r'(?:\d[\d,.]*\s*(?:건|명|%)|조사\s*결과|집계|증가율|차지했)')
ACTION = re.compile(r'(?:확인|비교|조회|점검|문의|취소|해지|신청|보관|이용|선택|살펴|주의|유의|할인|대상|조건|방법|절차|고객센터|요금제|위약금|약정|종료일|결제)')
EXPLANATORY = re.compile(r'(?:할\s*수\s*있|가능|합니다|됩니다|하세요|경우|방법|대상|조건|혜택|하려면|하려는|않습니다|됩니다)')
STOPWORDS={'어떻게','무엇','확인','방법','생활경제','이렇게','먼저','가이드','절약','매달','나가는','좋은','가지','알아보기'}


def profile_for(topic: str) -> list[tuple[str,str]]:
    t=topic.replace(' ','').casefold()
    if any(token in t for token in ('통신비','요금제','선택약정','휴대폰요금')):
        return list(STARTING_SOURCES['통신비'])
    if any(token in t for token in ('무료체험','정기결제','자동결제','구독취소')):
        return list(STARTING_SOURCES['정기결제'])
    return []


def clean_urls(lines: list[str]) -> list[str]:
    if not 1 <= len(lines) <= MAX_OFFICIAL_URLS:
        raise ValueError('공식 HTTPS 문서 URL을 1~3개 입력해 주세요.')
    urls=[]
    for line in lines:
        if not isinstance(line,str) or not line.strip():raise ValueError('빈 주소가 포함되어 있습니다.')
        url=validated_url(line,resolve_dns=False)
        if url not in urls: urls.append(url)
    if len(urls)!=len(lines):raise ValueError('중복 URL이 있습니다. 서로 다른 공식자료를 선택하세요.')
    return urls


def _topic_words(topic: str) -> list[str]:
    return [x.casefold() for x in re.findall(r'[가-힣a-zA-Z0-9]{2,}',topic)
            if len(x)>=2 and x not in STOPWORDS][:12]


def _excerpts(text: str) -> list[tuple[str,str]]:
    # Source is kept verbatim except whitespace collapsing. No rewriting or ellipsis.
    normalized=' '.join(text.split())
    sentences=re.split(r'(?<=[.!?。])\s+|\s*[▲▶▸]\s*',normalized)
    result=[]
    for s in sentences:
        if NOISE.search(s):continue
        # Avoid mixing long paragraphs. Long items require the user to find the relevant sentence.
        for segment in re.split(r'(?<=다\.)\s+|(?<=요\.)\s+',s):
            seg=segment.strip()
            if not 18<=len(seg)<=140:continue
            if not re.search('[가-힣]',seg):continue
            if not ACTION.search(seg) or not EXPLANATORY.search(seg):continue
            if STAT_ONLY.search(seg) and not re.search(r'확인|비교|조회|해지|주의|유의|대상|조건',seg):continue
            result.append((seg,s))
    for row in extract_action_excerpts(normalized,max_items=35):
        if 18<=len(row.original)<=140 and not NOISE.search(row.original):
            result.append((row.original,row.source_sentence))
    seen=set();out=[]
    for excerpt,parent in result:
        key=canon(excerpt)
        if key in seen:continue
        seen.add(key);out.append((excerpt,parent))
    return out


def _category(phrase: str) -> tuple[str,str]:
    """Headings describe terms literally present in the quote; they are not claims."""
    name=next((label for term,label in (
        ('요금제','요금제 비교·확인'),('선택약정','선택약정 조건'),
        ('할인반환금','할인반환금 확인'),('환불','환불 조건'),
        ('구독','구독 내용 확인'),('해지','해지 방법 확인'),
        ('단말기','단말기·지원금 확인'),('고객센터','고객센터 문의'),
        ('결제','결제 조건 확인'),('할인','할인 조건 확인'),
        ('상담','상담 안내')) if term in phrase),None)
    if re.search(r'해지|취소|신청|설정|메뉴|절차',phrase):return (name or '실행·해지 방법','method')
    if re.search(r'위약금|주의|유의|제외|대상|약정|조건',phrase):return (name or '조건·주의사항','caution')
    if re.search(r'상담|문의|피해|신고|고객센터',phrase):return (name or '문의·해결 경로','help')
    return (name or '확인·비교할 내용','checklist')


def _structured_excerpts(text: str, stats: dict) -> list[tuple[str, str]]:
    """Extract *literal* bounded clauses from the flattened source, never truncate.

    The HTML reader already flattens tags; original element boundaries cannot be
    reconstructed reliably here. Require a clear boundary in the captured text.
    """
    normalized = ' '.join(text.split())
    # Split only on visible sentence/section boundaries, not arbitrary length.
    chunks = re.split(r'(?<=[.!?。])\s+|\s*[■▶▸●]\s*|\s*[;；]\s*', normalized)
    extracted = []
    for chunk in chunks:
        chunk = chunk.strip()
        if len(chunk) > 140:
            stats['overlong_sections'] += 1
            continue
        if len(chunk) < 18 or not re.search(r'[가-힣]', chunk):
            continue
        if NOISE.search(chunk):
            stats['noise_sections'] += 1
            continue
        if not ACTION.search(chunk) and not re.search(r'대가족|다자녀|출산가구|적용대상|구비서류|신청방법|할인대상',chunk):
            continue
        # Section heading alone / rhetorical question cannot become actionable info.
        extracted.append((chunk, chunk))
    return extracted


def _html_block_excerpts(blocks: list[str], stats: dict) -> list[tuple[str,str,str]]:
    """Literal short HTML blocks; nearby heading is only evaluation context."""
    candidates=[]
    heading=''
    for block in blocks[:3000]:
        block=' '.join(str(block).split())
        if not block:continue
        # An HTML heading never becomes an excerpt by itself.
        if 3<=len(block)<=75 and (block.endswith(('?', '？', ':', '：'))
                or re.search(r'전기요금|대가족|다자녀|복지할인|신청방법|적용대상|할인대상|신청절차|신청안내',block)):
            if len(block)<45:heading=block
        # Expose independent complete clauses, without ellipsis or arbitrary chopping.
        segments=re.split(r'(?<=[.!?。])\s+|\s*[;；]\s*',block)
        for seg in segments:
            seg=seg.strip()
            if len(seg)>140:
                stats['html_overlong_blocks']=stats.get('html_overlong_blocks',0)+1
                continue
            if not 18<=len(seg)<=140 or not re.search('[가-힣]',seg):continue
            if NOISE.search(seg):continue
            if not (ACTION.search(seg) or re.search(r'적용대상|할인대상|대가족|다자녀|출산가구|구비서류',seg)):
                continue
            candidates.append((seg,seg,heading))
    return candidates


def extract_candidates(page:dict, topic:str, source_id:str, max_items:int=MAX_PER_SOURCE,
                       diagnostics:dict|None=None) -> list[dict]:
    """Read-only, traceable candidates; diagnostics are not fact verification."""
    text=page.get('text','')
    d={'source_id':source_id, 'text_chars':len(text) if isinstance(text,str) else 0,
       'excerpts_examined':0, 'eligible_before_merge':0, 'returned':0,
       'overlong_sections':0, 'noise_sections':0, 'rejection_counts':{},
       'rejection_examples':[], 'html_structure_preserved':bool(page.get('structured_blocks')),
       'html_blocks':len(page.get('structured_blocks') or []), 'html_overlong_blocks':0}
    if not isinstance(text,str) or len(text)<50:
        if diagnostics is not None:diagnostics.update(d)
        return []
    from .candidate_quality import evaluate, merge_candidates
    normalized=' '.join(text.split())
    excerpts=_excerpts(text)
    excerpts.extend(_structured_excerpts(text,d))
    structured=_html_block_excerpts(page.get("structured_blocks") or [],d)
    # Retain the existing conservative short-line extraction for regression.
    for line in text.splitlines():
        line = re.sub(r'^\s*[-•■▪□▶▸]+\s*', '', line).strip()
        for fragment in re.split(r'(?<=[.!?。])\s+|\s*[;；]\s*|(?<=:)\s*(?=[가-힣])|(?<=：)\s*(?=[가-힣])', line):
            fragment = ' '.join(fragment.split())
            if (18 <= len(fragment) <= 140 and re.search('[가-힣]', fragment)
                    and ACTION.search(fragment) and not NOISE.search(fragment)):
                excerpts.append((fragment, fragment))
    for sentence in re.split(r'(?<=[.!?。])\s+',normalized):
        if 18<=len(sentence)<=140 and ACTION.search(sentence) and not NOISE.search(sentence):
            excerpts.append((sentence,sentence))
    # Deduplicate by source literal, preserve trace and original characters.
    seen=set();pool=[]
    for original,parent,context in ([(a,b,"") for a,b in excerpts] + structured):
        if original in seen:continue
        seen.add(original)
        d['excerpts_examined']+=1
        assessment=evaluate(original,parent,normalized,topic,context=context)
        if not assessment['eligible']:
            reasons=assessment.get('relevance_evaluation',{}).get('excluded_reasons',[]) or ['기타 제외']
            for reason in reasons:d['rejection_counts'][reason]=d['rejection_counts'].get(reason,0)+1
            if len(d['rejection_examples'])<8:
                d['rejection_examples'].append({'excerpt':original[:160], 'reasons':list(reasons)})
            continue
        trace={'source_id':source_id,'source_url':page['url'],
               'source_snapshot_sha256':page.get('sha256',sha256(text.encode()).hexdigest()),
               'retrieved_at':page.get('retrieved_at',''), 'original':original,'parent_original':parent,
               'html_heading_context':context}
        pool.append({**trace,**assessment,'role':_category(original)[1],
                     'automatically_verified':False,'merged_evidence':[trace], 'merge_reasons':[]})
    # LIFEMONEY_SENTENCE_QUALITY_V1: preserve complete subscription procedures.
    from .subscription_excerpts import enrich_candidates
    pool=enrich_candidates(page,topic,source_id,pool,d)
    d['eligible_before_merge']=len(pool)
    output=merge_candidates(pool,min(MAX_REVIEW_CANDIDATES,max_items))
    d['returned']=len(output)
    if diagnostics is not None:diagnostics.update(d)
    return output


def research_official_sources(topic:str, urls:list[str], *, fetcher=fetch_official_page)->dict:
    """Only the caller's user-confirmed URLs are read. No search, publishing or paid API."""
    topic=' '.join(str(topic).split())
    if not 4 <= len(topic) <= 90:raise ValueError('주제를 4~90자로 입력해 주세요.')
    urls=clean_urls(urls)
    result={'topic':topic,'requested_urls':urls,'retrieved_at':datetime.now(timezone.utc).isoformat(),
            'status':'REVIEW_REQUIRED','automatic_fact_verification':False,
            'automatic_publication':False,'paid_api_calls':0,'source_records':[], 'source_snapshots':{}, 'candidates':[],
            'errors':[], 'user_selection_required':True, 'candidate_diagnostics':[]}
    for i,url in enumerate(urls,1):
        try:
            # Production fetcher validates public DNS, HTTPS and redirects again.
            page=fetcher(url)
            if page.get('url')!=url:raise ValueError('원문 URL이 승인한 URL과 다릅니다.')
            if page.get('source_method')=='USER_BROWSER_PASTE_UNVERIFIED':
                raise ValueError('온라인 조회가 아닌 복사 자료는 자동 수집으로 표시할 수 없습니다.')
            if not isinstance(page.get('text'),str) or len(page['text'])<50:
                raise ValueError('본문이 너무 짧습니다.')
            sid=f'S{i}'
            result['source_snapshots'][sid]={'url':url,'text':page['text'],
                'structured_blocks':page.get('structured_blocks',[]),
                'note':'조회 당시 저장한 원문 텍스트. 실제 페이지의 완전성·최신성은 별도 검토 필요'}
            result['source_records'].append({'id':sid,'url':url,'name':urlsplit(url).hostname,
                'retrieved_at':page.get('retrieved_at',''),
                'sha256':page.get('sha256',sha256(page['text'].encode()).hexdigest()),
                'source_method':page.get('source_method','TEST_SNAPSHOT' if fetcher is not fetch_official_page else 'ONLINE_HTTPS_FETCH')})
            diag={}
            result['candidates']+=extract_candidates(page,topic,sid,diagnostics=diag)
            result['candidate_diagnostics'].append(diag)
        except Exception as exc:
            result['errors'].append({'url':url,'error':str(exc)[:230]})
    from .candidate_quality import merge_candidates
    result['candidates']=merge_candidates(result['candidates'],MAX_REVIEW_CANDIDATES)
    result['candidate_display_limit']=MAX_REVIEW_CANDIDATES
    result['candidate_quality_version']=5
    if not result['source_records']:
        result['status']='FETCH_FAILED'
    elif not result['candidates']:
        result['status']='INSUFFICIENT_PRACTICAL_EVIDENCE'
    return result


def make_review_brief(report:dict, chosen:list[dict]) -> dict:
    """Convert explicitly chosen phrases to editable layout; NEVER fabricate missing details."""
    if 'evidence_gap_review' in report and not report['evidence_gap_review'].get('card_ready'):
        raise ValueError('추가 근거 필요: 근거 충족 검토 전 카드 원고 제작을 보류합니다.')
    if report.get('status')!='REVIEW_REQUIRED':
        raise ValueError('공식자료 읽기 또는 실용 정보 추출이 충분하지 않아 자동 원고 제작을 중단했습니다.')
    if not 3<=len(chosen)<=MAX_ITEMS:
        raise ValueError('검토 후 실용 정보 3~20개를 선택하세요. 선택하지 않은 항목은 추가하지 않습니다.')
    known={ (x['source_id'],x['original']):x for x in report['candidates']}
    sections=[];role_titles={'checklist':'확인할 내용','method':'이렇게 확인하세요',
                            'caution':'조건·주의사항','help':'문의·해결 경로'}
    grouped=[]
    for item in chosen:
        key=(item.get('source_id'),item.get('original'))
        if key not in known:raise ValueError('수집한 원문에 없는 항목은 근거 정보로 사용할 수 없습니다.')
        source=known[key]
        heading=str(item.get('heading',source['heading'])).strip()
        detail=str(item.get('detail',source['original'])).strip()
        if not heading or len(heading)>52 or not detail or len(detail)>140:
            raise ValueError('항목 제목 52자, 본문 140자 이하로 직접 수정해 주세요. 자동으로 자르지 않습니다.')
        # Edited excerpts remain unverified; trace records the exact source original.
        kind='source_based' if detail==source['original'] else 'general_tip'
        grouped.append({'heading':heading,'detail':detail,'sources':[source['source_id']],
                        'kind':kind})
    # Preserve selected ordering, split only at 4 items. This is not semantic grouping.
    for i in range(0,len(grouped),4):
        batch=grouped[i:i+4]
        ordinal=1+i//4
        sections.append({'role':'checklist','title':f'실천 정보 {ordinal} · 점검 목록',
                         'eyebrow':f'실용 정보 {ordinal}', 'subtitle':'공식 문서에서 확인한 내용 · 게시 전 재검토',
                         'footer':'메뉴·대상·조건은 공식 원문을 다시 확인하세요.',
                         'items':batch})
    sources=[{'id':r['id'],'name':r['name'],'url':r['url'],'checked_at':r['retrieved_at']} for r in report['source_records']]
    topic=report['topic']
    # Avoid promising savings or legal entitlements in the generic cover.
    brief={'id':'LIFEMONEY', 'topic':topic,
           'visual_style':'approved_editorial', 'sources':sources,
           'cover':{'eyebrow':'생활경제 · 오늘 점검할 내용',
                    'title':topic if len(topic)<=27 else topic[:27].rstrip()+'…',
                    'subtitle':'공식자료를 바탕으로 실천 정보를 정리했어요.',
                    'footer':'다음 장에서 확인하세요 →'},
           'sections':sections,
           'research_provenance':{'status':'REVIEW_REQUIRED','auto_fact_checked':False,
                                  'source_records':report['source_records'],
                                  'evidence_gap_review':report.get('evidence_gap_review'),
                                  'retrieval_history':report.get('retrieval_history',[]),
                                  'selections':[{'original':s['original'],'heading':s.get('heading'),
                                                 'detail':s.get('detail'), 'source_id':s['source_id'],
                                                 'parent_original':known[(s['source_id'],s['original'])]['parent_original'],
                                                 'quality':{k:known[(s['source_id'],s['original'])].get(k) for k in ('scores','relevance_evaluation','additional_checks','merged_evidence','merge_reasons','quality_review_required')}}
                                                for s in chosen],
                                  'disclaimer':'자동 원문 발췌는 정확성·최신성의 보증이 아닙니다. 수정 문구는 원문과 다시 대조해야 합니다.'}}
    pack=build_pack_from_brief(brief)
    validate_pack(pack)
    return brief


def find_public_official_candidates(topic:str, *, rss_reader=None, max_results:int=10, html_reader=None)->dict:
    """OPTIONAL public search discovery (Bing RSS, best effort). Not evidence.

    Search-engine results are untrusted pointers and must be selected by the user;
    none are downloaded as facts by this function. Query is public to search engine.
    RSS might be unsupported/blocked; manual URLs remain a fully functional fallback.
    """
    from urllib.parse import urlencode
    from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
    from urllib.error import URLError, HTTPError
    from xml.etree import ElementTree

    text=' '.join(str(topic).split())
    if not 4<=len(text)<=90:raise ValueError('검색 주제를 4~90자로 입력해 주세요.')
    from .search_policy import search_plan
    plan=search_plan(text)
    found=[];errors=[];requests=[]
    # Three issuer attempts + at most one simplified retry. Stop on a useful response.
    from .search_response import assess_response,simple_retry,browser_fallback
    attempts=list(plan)
    requests_seen=set();irrelevant_count=0
    for request_index,(phrase,domain) in enumerate(attempts,1):
        query=f'{phrase} {domain}'.strip()
        if query in requests_seen:continue
        requests_seen.add(query)
        endpoint='https://www.bing.com/search?'+urlencode({'q':query,'format':'rss','setlang':'ko'})
        record={'engine':'Bing RSS','attempt_kind':'issuer_search','request_id':request_index,'query':query,'endpoint':endpoint,'status':'FAILED',
                'transport_success':False,'parse_success':False,'returned_url_count':0,'raw_item_count':0,
                'http_status':None,'content_type':None,'reader':'TEST_FIXTURE' if rss_reader else 'LIVE_HTTP'}
        if not domain:record['attempt_kind']='simplified_retry'
        request_rows=[]
        try:
            if rss_reader is None:
                from .fact_verification import _NoRedirect
                client=build_opener(ProxyHandler(),_NoRedirect())
                req=Request(endpoint,headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36',
                                              'Accept':'application/rss+xml,application/xml,text/xml;q=0.9'})
                with client.open(req,timeout=12) as rsp:
                    record['http_status']=rsp.status
                    record['content_type']=rsp.headers.get_content_type()
                    record['transport_success']=True
                    if record['content_type'] not in ('application/rss+xml','application/xml','text/xml','text/plain'):
                        raise ValueError('검색 응답이 XML이 아닙니다.')
                    blob=rsp.read(220_001)
            else:
                blob=rss_reader(endpoint);record['transport_success']=True
            record['response_bytes']=len(blob)
            if len(blob)>220_000:raise ValueError('검색 결과가 너무 큽니다.')
            rss=ElementTree.fromstring(blob)
            # Accept standard RSS namespaces, but never treat arbitrary XML/HTML as empty RSS.
            local=lambda tag:tag.rsplit('}',1)[-1]
            if local(rss.tag)!='rss' or not any(local(c.tag)=='channel' for c in rss):
                raise ValueError('정상 RSS channel이 없는 응답입니다.')
            items=[i for i in rss.iter() if local(i.tag)=='item']
            record['parse_success']=True;record['status']='SUCCESS';record['raw_item_count']=len(items)
            for index,item in enumerate(items,1):
                fields={local(c.tag):(c.text or '').strip() for c in item}
                link=fields.get('link','');title=fields.get('title','')
                if link:record['returned_url_count']+=1
                request_rows.append({'title':title[:160],'url':link,'request_id':request_index,
                              'candidate_id':f'{request_index}:{index}',
                              'method':'SEARCH_LINK_ONLY_NOT_VERIFIED'})
        except Exception as exc:
            record['error_type']=type(exc).__name__;record['error']=str(exc)[:400]
            if isinstance(exc,HTTPError):record['http_status']=exc.code
            errors.append(f'{query}: {type(exc).__name__}: {exc}')
        if record['status']=='SUCCESS':
            record.update(assess_response(text,request_rows))
            if record['content_status']=='SEARCH_RESPONSE_IRRELEVANT':irrelevant_count+=1
        else:record.update(content_status='SEARCH_RESPONSE_FAILED',content_valid=False,topic_related_count=0,topic_unrelated_count=0,official_match_count=0)
        for row in request_rows:
            row['engine']='Bing RSS';row['response_content_status']=record['content_status']
        found.extend(request_rows);requests.append(record)
        if record['content_valid']:break
        # Two wholly irrelevant responses are enough: skip remaining long queries.
        if irrelevant_count>=2 or request_index==len(plan):
            if record['attempt_kind']=='simplified_retry':break
            del attempts[request_index:]
            retry=(simple_retry(text),'')
            if retry[0] not in requests_seen:attempts.append(retry)
    # P21_P3_ALTERNATE_SEARCH: do not keep retrying a broken Bing response.
    # A fully mocked Bing test stays offline unless an HTML fixture is supplied.
    if not any(r['content_valid'] for r in requests) and (rss_reader is None or html_reader is not None):
        from .search_fallback import search_ddg_html
        alt = search_ddg_html(text, plan, reader=html_reader,
                              request_id_start=len(requests)+1)
        found.extend(alt['rows'])
        requests.extend(alt['requests'])
        errors.extend(alt['errors'])
    fallback=browser_fallback(text) if not any(r['content_valid'] for r in requests) else None
    from .research_support import rank_results
    return rank_results({'topic':text,'search_provider':'Bing RSS + DuckDuckGo HTML (availability not guaranteed)',
            'raw_results':found,'requests':requests,'max_results':max_results,
            'queries':[r['query'] for r in requests], 'errors':errors,
            'fallback':fallback,'retry_limit':7,'alternate_search_limit':3,'repeated_irrelevant_responses':irrelevant_count,
            'search_results_are_not_evidence':True,'user_approval_required':True,'paid_api_calls':0}, {'topic':text})
