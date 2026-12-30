"""Convert a human-reviewed, source-linked editorial outline into 2-6 carousel cards.

This is a deterministic layout helper, *not* web research, text generation or fact checking.
Never truncate or synthesize a statement; overflow requires more cards or editing.
"""
from __future__ import annotations
from copy import deepcopy
from math import ceil

ALLOWED_ROLES={'checklist','method','caution','help','action'}


def build_pack_from_brief(brief:dict)->dict:
    if not isinstance(brief,dict):
        raise ValueError('검토용 콘텐츠 개요는 JSON 객체여야 합니다.')
    for key in ('topic','sources','cover','sections'):
        if key not in brief:
            raise ValueError(f'필수 항목 누락: {key}')
    if not isinstance(brief['cover'],dict):
        raise ValueError('표지 설정은 객체여야 합니다.')
    if not isinstance(brief['sections'],list) or not brief['sections']:
        raise ValueError('2장 이후의 실용 정보 구성이 필요합니다.')
    cover={k:deepcopy(v) for k,v in brief['cover'].items() if k in ('title','eyebrow','subtitle','footer')}
    cover['role']='cover'
    cover['items']=[]
    cards=[cover]
    for sect in brief['sections']:
        if not isinstance(sect,dict) or sect.get('role') not in ALLOWED_ROLES:
            raise ValueError('정보 그룹 역할을 확인하세요: checklist/method/caution/help/action')
        facts=sect.get('items')
        if not isinstance(facts,list) or not facts:
            raise ValueError('정보 그룹에 출처가 연결된 항목을 1개 이상 입력하세요.')
        # Group order is fixed to the author's sequence, no silent deleting or rearranging.
        count=ceil(len(facts)/4)
        for j in range(count):
            copy=deepcopy({k:v for k,v in sect.items() if k!='items'})
            original_title=str(copy.get('title','')).strip()
            copy['title']=(f'{original_title} ({j+1}/{count})' if count>1 else original_title)
            copy['items']=deepcopy(facts[4*j:4*(j+1)])
            # Only the final split card gets the concluding/footer note.
            if j < count-1:
                copy['footer']=''
                copy['footer_sources']=[]
            cards.append(copy)
    if len(cards)>6:
        raise ValueError(f'총 {len(cards)}장이 필요합니다. 6장을 초과하므로 내용을 검토해 다시 구성하세요. 항목은 삭제하지 않았습니다.')
    pack={'id':str(brief.get('id','LIFEMONEY')).strip(),
            'topic':brief['topic'],
            'editorial_policy':'입력된 사람이 검토한 항목만 카드 수에 맞게 자동 배분. 사실 검증 아님.',
            'sources':deepcopy(brief['sources']),
            'visual_style':brief.get('visual_style','approved_editorial'),
            'cards':cards}
    # Preserve edit-to-original trace in compiled pack, not just the working brief.
    if 'research_provenance' in brief:
        pack['research_provenance']=deepcopy(brief['research_provenance'])
    return pack
