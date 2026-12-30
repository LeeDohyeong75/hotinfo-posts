"""Pilot 14: action-first, strictly source-grounded information selection.

ONE user-authorized HTML snapshot. These are LEXICAL heuristics, not evidence of
truth, completeness or a legal right. Exact original sentences are preserved,
reviewed by a person, and are never published automatically. No network/AI.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import unicodedata

# Positive terms are kept tight. Words such as 결제, 피해구제, 신청 or 유료 alone
# often occur in historical statistics and do NOT prove that a tip is actionable.
_CHECK=re.compile(r'(?:확인|점검|살펴보|비교|조회|찾아보|챙겨보|검토)(?:해|하|할|해야|하시|하세요|하십시오|해두|해\s*두|해\s*보|할\s*수)|미리\s*확인|사전(?:에)?\s*확인')
_ACT=re.compile(r'(?:보관|기록|저장|연락|문의|접수|신고|상담|취소|해지|신청|요청)(?:하(?:세요|시|기|도록|면|여)|해(?:야|두|보|주세요)|할\s*수\s*있|하는\s*방법|\s*(?:방법|절차))')
_ADVICE=re.compile(r'하시기\s*바랍니다|하십시오|하세요|해야\s*합니다|해\s*두시|유의(?:사항|하시|해야|하세요)|주의(?:사항|하시|하세요|해야)|꼼꼼(?:히|하게)|반드시|권고(?:합니다|드립|하였|했다)|사전에|미리\s*(?:확인|등록|챙겨|보관)')
_WHERE=('고객센터','홈페이지','웹사이트','안내문','설정','계약서','요금표','명세서',
        '영수증','앱','서비스 해지','구독 관리','결제 내역','결제내역','연락처','1372','소비자상담센터')
_WHEN=('기간','종료일','유료 전환','유료로 전환','정기 결제로 자동 전환','최초 결제일',
       '결제 예정일','결제 수단','조건','위약금','환불','환급','약정','제외','예외','해지 방법')
_HELP=('1372','소비자상담센터','상담센터','고객센터 연락처','상담을 신청','상담을 요청')
_CAUTION=('주의','유의','확인해야','피해를 예방','꼼꼼','자동 전환','미리 확인','반드시 확인')
_STATS=re.compile(r'\d[\d,.]*(?:\s*%|\s*건|\s*명|\s*곳|\s*원)|(?:접수|피해구제)\s*(?:현황|건수)|\b(?:집계|분석 결과)\b|가장\s*많았|차지했|증가했')
_ORG_STATEMENT=re.compile(r'(?:한국소비자원|위원회|공정거래위원회|정부|관계기관)(?:은|는|이|가)\s*.{0,80}(?:사업자|개선|통보|조사결과|권고|계획)')
_EXCLUDE=re.compile(r'개인정보처리방침|저작권|전체메뉴|회원가입|사이트맵|로그인|주소복사|원장\s+[가-힣]{2,4}$')

CATEGORY_LABELS={
    'HOW_TO_ACT':'실행·해지·확인 방법',
    'WHERE_TO_CHECK':'확인할 위치·연락처',
    'CONDITIONS_AND_WARNINGS':'기간·조건·주의사항',
    'HELP_AND_REMEDY':'상담·해결 경로',
}


def canon(text: str) -> str:
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', text)).strip().casefold()


def actionable_score(sentence: str) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
    """Prioritize reader-directed, practical steps. Never treat the score as fact verification.

    Requires *behavioral guidance*, not merely a topical verb or numeric result.
    The returned categories are only descriptions of lexical signals, not claims that
    an exact app menu, refund entitlement, or deadline has been established.
    """
    s=' '.join(sentence.split())
    has_check=bool(_CHECK.search(s))
    has_act=bool(_ACT.search(s))
    has_advice=bool(_ADVICE.search(s))
    has_where=any(w in s for w in _WHERE)
    has_when=any(w in s for w in _WHEN)
    has_help=any(w in s for w in _HELP)
    has_caution=any(w in s for w in _CAUTION)
    is_statistics=bool(_STATS.search(s))
    is_organizational=bool(_ORG_STATEMENT.search(s)) and not re.search(r'소비자\s*여러분|소비자는|소비자들이|이용자는|이용할\s*때',s)
    # Agency enforcement plans and historical case counts are NOT user guidance.
    is_practical=(has_check or has_act or (has_advice and (has_where or has_when))) and not is_organizational
    cats=[]
    if is_practical:
        if has_check or has_act:cats.append('HOW_TO_ACT')
        if has_where:cats.append('WHERE_TO_CHECK')
        if has_when or has_caution:cats.append('CONDITIONS_AND_WARNINGS')
        if has_help:cats.append('HELP_AND_REMEDY')
    if not cats:return (0,(),('BACKGROUND_STATISTICS' if is_statistics else 'NO_CLEAR_STEP',))
    score=40 + 14*int(has_check) + 14*int(has_act) + 9*int(has_advice)
    score+=10*int(has_where)+6*int(has_when)+7*int(has_help)+3*int(has_caution)
    score-=22*int(is_statistics)
    if len(s)>165:score-=7
    return max(score,1),tuple(cats),('HISTORICAL_NUMBERS_PRESENT',) if is_statistics else ()


@dataclass(frozen=True)
class EvidenceCandidate:
    original: str
    categories: tuple[str, ...]
    matches: tuple[str, ...]
    score: int
    source_sentence_index: int
    source_validation: str = 'ORIGINAL_EXCERPT_NOT_FACT_VERIFIED'


def extract_practical_candidates(page_text: str, primary: list[str],
                                 keywords: tuple[str, ...], max_items: int=6) -> list[EvidenceCandidate]:
    """Exact, non-duplicate, action-oriented excerpts; 0 if no trustworthy-looking tips.

    Preserves text/qualifiers; never guesses a refund right or an app-specific path.
    """
    if not isinstance(page_text,str) or max_items not in range(1,7):return []
    text=' '.join(page_text.split())
    primary_norm={canon(p) for p in primary}
    sentences=re.split(r'(?<=[.!?。])\s+',text)
    candidates=[];seen=set()
    for index,raw in enumerate(sentences):
        s=raw.strip();key=canon(s)
        if not 28<=len(s)<=240 or key in primary_norm or key in seen:continue
        if _EXCLUDE.search(s) or 'http' in s.lower() or '@' in s or not re.search('[가-힣]',s):continue
        keyword_hits=[k for k in keywords if len(k)>=2 and canon(k) in key]
        if not keyword_hits:continue
        strength,cats,_=actionable_score(s)
        if not strength or not cats:continue
        # A long bulleted passage might lose context when lifted. Keep whole sentence
        # if it fits, mark for user scrutiny rather than splicing arbitrary clauses.
        seen.add(key)
        candidates.append(EvidenceCandidate(s,cats,tuple(keyword_hits),strength+4*len(keyword_hits),index))
    # Prefer ACTUAL steps over stats, but present selected excerpts in source order.
    selected=sorted(sorted(candidates,key=lambda x:(-x.score,x.source_sentence_index))[:max_items],
                    key=lambda x:x.source_sentence_index)
    return selected


def practical_coverage(primary: list[str], candidates: list[EvidenceCandidate]) -> dict:
    """Checklist signal coverage is *not* a claim that instructions are complete."""
    cats=set()
    for s in primary:
        _,c,_=actionable_score(s);cats.update(c)
    for candidate in candidates:cats.update(candidate.categories)
    return {
        'covered_signals':sorted(cats),
        'missing_signals':[c for c in CATEGORY_LABELS if c not in cats],
        'covered_labels':[CATEGORY_LABELS[c] for c in CATEGORY_LABELS if c in cats],
        'missing_labels':[CATEGORY_LABELS[c] for c in CATEGORY_LABELS if c not in cats],
        'note':'원문에서 감지된 표현의 종류일 뿐 실제 경로·절차·권리·최신성을 확인한 것은 아닙니다.',
    }


def candidate_report(candidates:list[EvidenceCandidate],url:str,snapshot_sha256:str,
                     primary:list[str]|None=None)->dict:
    coverage=practical_coverage(primary or [],candidates)
    return {
        'version':'official_action_first_pilot14_v1',
        'source_url':url,'source_snapshot_sha256':snapshot_sha256,
        'status':'REVIEW_REQUIRED','publication_approved':False,
        'automatic_fact_verification':False,'user_approval_required':True,
        'extra_items':len(candidates),
        'evidence_candidates':[asdict(c) for c in candidates],
        'coverage':coverage,
        'limitations':[
            '행동 지침 우선 순위는 단어·문장 형태 기반 휴리스틱입니다. 정확성과 최신성을 보장하지 않습니다.',
            '출처가 안내하지 않은 앱별 메뉴, 환불 가능 여부, 금액·기한을 지어내지 않습니다.',
            '원문 발췌문 앞뒤의 예외·각주·적용 조건은 사람이 전체 글과 대조해야 합니다.',
            '정보 후보를 사용자가 개별 선택해도 게시 승인으로 간주하지 않습니다.',
        ],'paid_api_calls':0,'automatic_publication':False,
    }
