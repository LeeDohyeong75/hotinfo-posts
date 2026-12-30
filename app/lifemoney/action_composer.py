"""Pilot 16: source-anchored reader-action cards, not an LLM or legal verifier.

Extract exact clauses from ONE authorized source snapshot. Never invent steps, phone
numbers, dates, refund rights, app-menu instructions or source sentences. Action
clauses in bullet lists may be displayed separately, with full parent provenance.
All candidates require opt-in and independent editorial/source review before post.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import re
from .source_value import actionable_score, canon

BULLET = re.compile(r'\s*[▲△▶▸]\s*')
STATS = re.compile(r'\d[\d,.]*\s*(?:건|명|%|억원|만원)|집계|조사\s*결과|차지했|나타났다')
ATTRIBUTION = re.compile(r'^(?:한국소비자원|공정거래위원회|정부|관계기관)(?:은|는|이|가)\s*.{0,60}(?:사업자|개선|통보|권고할\s*계획)')
SITE_NOISE = re.compile(r'개인정보처리방침|로그인|주소복사|저작권|이전글|다음글|전체메뉴|사이트맵')

STAGE_LABELS={
    'AVOID_PROMOTION':'가입 전 주의',
    'CHECK_TRIAL_TERMS':'체험 기간·결제 조건',
    'CHECK_CANCEL_PATH':'해지 방법·연락처',
    'HELP_AND_REMEDY':'피해 발생 시 문의',
}
STAGE_PRIORITY=tuple(STAGE_LABELS)


@dataclass(frozen=True)
class ActionExcerpt:
    original: str
    category: str
    source_sentence: str
    source_sentence_index: int
    extraction: str  # FULL_SENTENCE | SOURCE_BULLET | SOURCE_CONTACT
    score: int
    requires_human_review: bool = True

    @property
    def categories(self):
        return ('HELP_AND_REMEDY',) if self.category=='HELP_AND_REMEDY' else ('HOW_TO_ACT',)


def _stage(s: str) -> str | None:
    # 1372 is a contact fact in source, NOT proof of a remedy/eligibility.
    if '1372' in s and ('소비자상담센터' in s or '국번없이' in s or '국번 없이' in s):
        return 'HELP_AND_REMEDY'
    if re.search(r'해지\s*방법|해지\s*절차|계약\s*해지|고객센터\s*연락처',s) and re.search(r'확인|문의|연락|알아두|파악',s):
        return 'CHECK_CANCEL_PATH'
    if re.search(r'(?:무료\s*체험\s*기간|종료일|유료\s*전환|결제\s*수단|약정|계약\s*조건)',s) and re.search(r'확인|유의|주의|살펴|점검',s):
        return 'CHECK_TRIAL_TERMS'
    if re.search(r'현혹되지\s*말|주의하|유의하|신중하|꼼꼼히\s*확인',s):
        return 'AVOID_PROMOTION'
    return None


def _extract_contact(segment: str) -> str | None:
    if '1372' not in segment:return None
    match=re.search(r'(?:국번\s*없이\s*1372|1372\s*소비자상담센터|1372소비자상담센터)',segment)
    return match.group(0) if match else None


def extract_action_excerpts(page_text: str, *, max_items: int=10)->list[ActionExcerpt]:
    """Source-exact short guidance fragments including ▲ bullets and contact items.

    Parent is always displayed for review; excerpts preserve exact source text
    modulo collapsing whitespace. Overlong or mixed claims are NOT auto-rewritten.
    """
    if not isinstance(page_text,str) or not page_text.strip() or not 1 <= max_items <= 40:
        return []
    text=' '.join(page_text.split())
    sentences=re.split(r'(?<=[.!?。])\s+',text)
    result=[];seen=set()
    for i,parent in enumerate(sentences):
        if SITE_NOISE.search(parent):continue
        parts=BULLET.split(parent) if BULLET.search(parent) else [parent]
        has_bullets=len(parts)>1
        for idx,part in enumerate(parts):
            if has_bullets and idx==0:continue  # attribution is not advice
            excerpt=part.strip().strip(' ,;:')
            if not excerpt or len(excerpt)>225 or not re.search('[가-힣]',excerpt):continue
            if STATS.search(excerpt) and not re.search(r'(?:확인하|확인해|꼼꼼|반드시|유의|주의|해지\s*방법|국번\s*없이)',excerpt):
                continue
            if ATTRIBUTION.search(excerpt):continue
            stage=_stage(excerpt)
            if stage!='HELP_AND_REMEDY' and not actionable_score(excerpt)[1]:
                # '현혹되지 말 것' is an explicit advisory without imperative ending.
                if not (stage=='AVOID_PROMOTION' and re.search(r'현혹되지\s*말',excerpt)):
                    continue
            if not stage:continue
            if stage=='HELP_AND_REMEDY':
                contact=_extract_contact(excerpt)
                if not contact:continue
                excerpt=contact
            if len(excerpt)<12 and stage!='HELP_AND_REMEDY':continue
            key=canon(excerpt)
            if key in seen:continue
            seen.add(key)
            score=50+(17 if stage=='CHECK_CANCEL_PATH' else 12 if stage=='CHECK_TRIAL_TERMS' else 5)
            score+=10 if has_bullets else 0
            score-=15 if STATS.search(excerpt) else 0
            if len(excerpt)>145:score-=8
            result.append(ActionExcerpt(excerpt,stage,parent,i,
                                        'SOURCE_CONTACT' if stage=='HELP_AND_REMEDY' else
                                        'SOURCE_BULLET' if has_bullets else 'FULL_SENTENCE',score))
    # Stage coverage before duplicates, then source order for user comprehension.
    result.sort(key=lambda x:(-x.score,x.source_sentence_index))
    return result[:max_items]


def compose_action_plan(page_text: str, *, source_url: str, snapshot_sha256: str)->dict:
    """Prefer 3 complementary actions; never use historical counts to fill a gap."""
    excerpts=extract_action_excerpts(page_text,max_items=30)
    selected=[]
    for stage in STAGE_PRIORITY:
        candidates=[x for x in excerpts if x.category==stage]
        if candidates and len(selected)<3:
            selected.append(candidates[0])
    if len(selected)<3:
        for item in excerpts:
            if item not in selected and len(selected)<3:selected.append(item)
    primary=selected[:3] if len(selected)>=3 else []
    extras=[x for x in excerpts if x not in primary][:6]
    covered={x.category for x in excerpts}
    missing=[s for s in STAGE_PRIORITY if s not in covered]
    return {'version':'reader_action_pilot16_v1','status':'REVIEW_REQUIRED',
            'source_url':source_url,'source_snapshot_sha256':snapshot_sha256,
            'primary':[asdict(c) for c in primary],
            'extras':[asdict(c) for c in extras],
            'primary_action_count':len(primary),
            'action_draft_available':len(primary)==3,
            'covered_stages':[STAGE_LABELS[s] for s in STAGE_PRIORITY if s in covered],
            'missing_stages':[STAGE_LABELS[s] for s in missing],
            'warnings':[
                '원문에 보이는 행동 문구를 분리한 검토용 초안입니다. 정확성·최신성·법적 권리 증명이 아닙니다.',
                '▲ 항목의 앞뒤 조건·귀속 문장과 출처를 사람이 함께 확인해야 합니다.',
                '출처에 없는 앱 메뉴, 환불 자격, 기간, 상담 번호를 추가하지 않습니다.',
                '행동 지침 3개 미만이면 통계로 채우지 않고 추천 초안을 만들지 않습니다.',
            ],
            'requires_human_review':True,'publication_approved':False,
            'automatic_fact_verification':False,'paid_api_calls':0,
            'automatic_publication':False}
