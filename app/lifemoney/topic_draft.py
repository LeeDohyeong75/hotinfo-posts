"""Pilot 9: explicit official-source, extractive, human-reviewed starter draft.

No web search engine, LLM, paid API, publication, scheduled work, or inferred facts.
One user-authorized official HTML fetch; draft only uses verbatim source sentences.
"""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import re
import unicodedata
from .core import Topic
from .topic_editor import build_editorial_bundle
from .fact_verification import fetch_official_page, validated_url, compare_sources, build_manual_source_snapshot
from .source_value import extract_practical_candidates, candidate_report, actionable_score, practical_coverage, EvidenceCandidate, canon
from .action_composer import compose_action_plan, ActionExcerpt, STAGE_LABELS

@dataclass(frozen=True)
class SourceTopic:
    label: str
    title: str
    keywords: tuple[str,...]
    official_url: str

# A small, transparent, manually registered official HTML source (not a search engine).
# Historical release; the retrieved content can change and MUST be reviewed.
SOURCE_TOPICS=(
    SourceTopic('온라인 무료 체험·정기결제 피해 예방 (2025 자료)',
        '무료 체험 후 자동결제, 공식 안내에서 확인할 점',
        ('무료 체험','피해구제','정기결제','해지','결제'),
        'https://www.kca.go.kr/home/sub.do?menukey=4005&mode=view&no=1003905182'),
    SourceTopic('헬스장 구독·중도해지 피해 예방 (2025 자료)',
        '헬스장 구독 계약, 공식 안내에서 확인할 점',
        ('헬스장','구독서비스','계약해지','환급','자동결제'),
        'https://www.kca.go.kr/home/sub.do?menukey=4005&mode=view&no=1003870395&page=1'),
)

class DraftError(ValueError):pass

_DISCARD=re.compile(r'(개인정보처리방침|저작권|관련사이트|전체메뉴|사이트맵|로그인|회원가입|주소복사|본문바로가기)')

def _canon(text:str)->str:
    return ' '.join(unicodedata.normalize('NFKC',text).split()).casefold()


def select_evidence_sentences(page_text:str, keywords:tuple[str,...], limit:int=3)->list[str]:
    """Select full, literal source sentences, never invent a claim or concatenate excerpts.

    This is keyword scoring, not semantic verification. Human review is mandatory.
    """
    if not keywords or not page_text.strip():return []
    # Accept Korean formal sentences and standard .!? punctuation; no sentence rewriting.
    pieces=re.split(r'(?<=[.!?。])\s+', ' '.join(page_text.split()))
    pool=[];seen=set()
    for i,raw in enumerate(pieces):
        s=raw.strip()
        if not 28 <= len(s) <= 225 or _DISCARD.search(s):continue
        if not re.search(r'[가-힣]',s):continue
        if 'http' in s.lower() or '@' in s or '※' in s:continue
        hits=sum(_canon(k) in _canon(s) for k in keywords if len(k)>=2)
        if hits<1:continue
        key=_canon(s)
        if key in seen:continue
        seen.add(key)
        # Reader-directed advice gets priority over historical counts. Keep full
        # original sentences; do not create a missing how-to or refund claim.
        practical,categories,_=actionable_score(s)
        score=hits*18 + (practical if categories else 0) - (len(s)//60)
        if not categories and re.search(r'\d+\s*(?:건|명|원|%)',s):score-=14
        pool.append((score,i,s))
    pool.sort(key=lambda row:(-row[0],row[1]))
    return [x[2] for x in pool[:limit]] if len(pool)>=limit else []


def build_review_draft(spec:SourceTopic, *, fetcher=fetch_official_page)->dict:
    """One approved source read, source-grounded draft + evidence comparison from same snapshot."""
    if not spec.title or not spec.keywords:raise DraftError('제목과 관련 키워드가 필요합니다.')
    url=validated_url(spec.official_url,resolve_dns=(fetcher is fetch_official_page))
    page=fetcher(url)
    text=page.get('text','')
    if not isinstance(text,str) or len(text)<50:raise DraftError('공식 문서 본문을 읽을 수 없어 초안을 만들지 않았습니다.')
    points=select_evidence_sentences(text,spec.keywords)
    if len(points)!=3:
        raise DraftError('관련된 완전한 원문 문장 3개를 안전하게 찾지 못했습니다. 내용을 생성하지 않았습니다. 다른 공식 HTML 자료를 선택해 주세요.')
    topic=Topic(spec.title,points,[url],kind='생활경제',demo=True)
    # Reuse EXACT retrieved snapshot, avoiding an unapproved second network access.
    def cached_fetch(request_url):
        if request_url!=url:raise DraftError('승인하지 않은 URL은 재조회하지 않습니다.')
        return page
    source_method=page.get('source_method','ONLINE_HTTPS_FETCH' if fetcher is fetch_official_page else 'TEST_SNAPSHOT')
    report=compare_sources(topic,fetcher=cached_fetch)
    report['source_method']=source_method
    report['manual_source_unverified']=source_method=='USER_BROWSER_PASTE_UNVERIFIED'
    if report['manual_source_unverified']:
        for item in report.get('sources',[]):
            if item.get('status')=='RETRIEVED':item['status']='USER_PASTED_UNVERIFIED'
    # Optional original sentences from SAME authorized snapshot; human must opt in.
    candidates=extract_practical_candidates(text,points,spec.keywords,max_items=6)
    practical_report=candidate_report(candidates,url,page.get('sha256',sha256(text.encode()).hexdigest()),points)
    primary_count=sum(bool(actionable_score(p)[1]) for p in points)
    # Reader-focused option: exact original ▲ clauses, never newly authored facts.
    # Keep this separate from the legacy 3-sentence source excerpt draft, so
    # people can compare both approaches and explicitly approve the final copy.
    action_plan=compose_action_plan(text,source_url=url,
                                    snapshot_sha256=page.get('sha256',sha256(text.encode()).hexdigest()))
    action_topic=None;action_report=None
    if action_plan['action_draft_available']:
        action_points=[p['original'] for p in action_plan['primary']]
        action_topic=Topic(spec.title,action_points,[url],kind='생활경제',demo=True)
        action_report=compare_sources(action_topic,fetcher=cached_fetch)
        action_report['source_method']=source_method
        action_report['manual_source_unverified']=source_method=='USER_BROWSER_PASTE_UNVERIFIED'
        action_report['publication_approved']=False
        action_report['reader_action_review_required']=True
        if action_report['manual_source_unverified']:
            for item in action_report.get('sources',[]):
                if item.get('status')=='RETRIEVED':item['status']='USER_PASTED_UNVERIFIED'
    # Avoid re-adding a full parent sentence already represented by its ▲ clause.
    action_primary=action_plan['primary']
    duplicate=lambda original:any(p['original'] in original or original in p['original'] for p in action_primary)
    action_extras=[EvidenceCandidate(original=p['original'],categories=('HELP_AND_REMEDY',) if p['category']=='HELP_AND_REMEDY' else ('HOW_TO_ACT',),
                                     matches=tuple(),score=p['score'],source_sentence_index=p['source_sentence_index'])
                   for p in action_plan['extras'] if not duplicate(p['original'])
                   and not any(canon(p['original'])==canon(x) for x in points)]
    # Include practical original sentence candidates only if not already covered.
    available_extras=action_extras[:]
    for c in candidates:
        if any(canon(c.original) == canon(x.original) or canon(x.original) in canon(c.original) or canon(c.original) in canon(x.original)
               for x in available_extras):continue
        if duplicate(c.original):continue
        if any(canon(c.original)==canon(p) for p in points):continue
        available_extras.append(c)
    candidates=available_extras[:6]
    practical_report=candidate_report(candidates,url,page.get('sha256',sha256(text.encode()).hexdigest()),points)
    editorial=build_editorial_bundle(points)
    editorial_topic=Topic(spec.title,editorial['points'],[url],kind='생활경제',demo=True)
    editorial_report=compare_sources(editorial_topic,fetcher=cached_fetch)
    editorial_report['source_method']=source_method
    editorial_report['manual_source_unverified']=source_method=='USER_BROWSER_PASTE_UNVERIFIED'
    if editorial_report['manual_source_unverified']:
        for item in editorial_report.get('sources',[]):
            if item.get('status')=='RETRIEVED':item['status']='USER_PASTED_UNVERIFIED'
    editorial_report['editorial_review_required']=True
    editorial_report['publication_approved']=False
    editorial_report['edit_trace']=editorial['edits']
    editorial_report['source_excerpt_review_required']=True
    editorial_report['edited_from_sha256']=[x['original_sha256'] for x in editorial['edits']]
    report['draft_origin']='official_verbatim_excerpts'
    report['draft_user_review_required']=True
    report['source_snapshot_sha256']=page.get('sha256',sha256(text.encode()).hexdigest())
    report['publication_approved']=False
    report['automatic_fact_verification']=False
    report['paid_api_calls']=0
    return {'topic':topic,'report':report,'practical_candidates':candidates,
            'action_plan':action_plan,'action_topic':action_topic,'action_report':action_report,
            'practical_report':practical_report,'primary_actionable_count':primary_count,'editorial':editorial,
            'editorial_topic':editorial_topic,'editorial_report':editorial_report,
            'retrieved_at':page.get('retrieved_at',''), 'source_method':source_method,
            'manual_source_unverified':source_method=='USER_BROWSER_PASTE_UNVERIFIED',
            'source_sha256':report['source_snapshot_sha256'],
            'network_requests':1 if fetcher is fetch_official_page else 0,
            'notice':'수동 원문은 사용자가 복사한 텍스트이며 온라인 검증된 원문이 아닙니다. 공식자료의 최신성·의미·조건은 사람이 확인해야 하며 자동 발행하지 않습니다.' if source_method=='USER_BROWSER_PASTE_UNVERIFIED' else '공식 자료에서 찾은 문장을 옮긴 편집용 초안입니다. 출처의 최신성·의미·조건은 사람이 확인해야 하며 자동 발행하지 않습니다.'}
