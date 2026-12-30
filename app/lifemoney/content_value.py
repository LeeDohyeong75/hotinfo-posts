"""Pilot 12. First card is a hook; remaining cards must carry supplied useful information.

Offline, deterministic content planning. Not semantic factual verification.
Never invent facts or delete a supplied item merely to make typography attractive.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, asdict
import re


ACTION = ('확인', '조회', '해지', '변경', '취소', '문의', '신청', '접수', '비교', '기록',
          '점검', '방문', '설정', '검색', '저장', '신고', '찾아', '결제', '체크')
CONDITIONS = ('조건', '기준', '기간', '기한', '이내', '이후', '이전', '부터', '까지',
              '대상', '제외', '제한', '약정', '위약금', '수수료', '환불', '무료', '유료',
              '종료일', '결제일', '등록', '미만', '이상')
WHERE = ('앱', '홈페이지', '웹사이트', '고객센터', '설정', '메뉴', '계좌', '카드', '은행',
         '공식', '고지서', '명세서', '계약서', '거래내역', '문자', '안내문')


def supplied_items(points: list[str], detail_text: str='') -> list[str]:
    """Read the original claims once, in original order."""
    return [s.strip() for s in list(points)[:3] + detail_text.splitlines() if s.strip()]


def _normalized(s: str) -> str:
    return re.sub(r'\s+', ' ', str(s)).strip()


def information_pages(points: list[str], detail_text: str, count: int) -> list[list[str]]:
    """Put ALL verified-by-user-input content only on cards 2+, with 1–4 items/page.

    No summarizing, dropping, repeating, splitting claims at arbitrary punctuation,
    or fabricating a concluding tip. If it doesn't fit, choose more cards or rewrite
    the content manually after checking the source.
    """
    if count < 2 or count > 6:
        raise ValueError('실용 정보 분할은 2~6장 캐러셀에서만 사용할 수 있습니다.')
    items = supplied_items(points, detail_text)
    n_pages = count - 1
    max_items = 4 if count == 2 else 3 * n_pages
    if len(items) > max_items:
        raise ValueError(f'{len(items)}개 정보가 {count}장 카드에 들어가지 않습니다. 카드 수를 늘리거나 출처 확인 후 내용을 나누세요. 정보는 자동 삭제하지 않습니다.')
    if len(items) < n_pages:
        raise ValueError('실제 정보 개수보다 카드 수가 많습니다. 내용 없이 카드를 추가하지 않습니다.')
    each, remainder = divmod(len(items), n_pages)
    sizes = [each + (i < remainder) for i in range(n_pages)]
    out=[]; pos=0
    for size in sizes:
        out.append(items[pos:pos+size]);pos+=size
    assert pos == len(items)
    return out


def overly_dense(points: list[str], detail_text: str) -> bool:
    """A conservative length signal, not automatic rewriting."""
    items = supplied_items(points, detail_text)
    return any(len(s) > 75 for s in items) or sum(len(x) for x in items) > 185


def report_information_value(cards: list, points: list[str], detail_text: str,
                             *, user_edited: bool=False) -> dict:
    """A transparent heuristic report; evidence links alone do not verify facts."""
    expected=supplied_items(points,detail_text)
    actual=[str(entry).strip() for c in cards[1:] for entry in c.bullets if str(entry).strip()]
    # Normalize only whitespace; never assume two paraphrases are equivalent.
    exp=Counter(map(_normalized,expected)); got=Counter(map(_normalized,actual))
    missing=list((exp-got).elements())
    added=list((got-exp).elements())
    actions=sum(any(token in entry for token in ACTION) for entry in actual)
    conditions=sum(any(token in entry for token in CONDITIONS) for entry in actual)
    paths=sum(any(token in entry for token in WHERE) for entry in actual)
    numeric=sum(bool(re.search(r'\d',entry)) for entry in actual)
    warnings=[]
    if missing:
        warnings.append('원고 입력 정보와 최종 카드 사이에 차이가 있습니다. 편집으로 삭제한 사실·조건이 있는지 확인하세요.')
    if added:
        warnings.append('최종 카드에 입력 원고 밖의 새 표현이 있습니다. 공식 원문을 다시 대조하세요.')
    if len(actual) < 3:
        warnings.append('정보 카드의 본문이 적습니다. 확인 경로·방법·조건 등 실용적 설명이 충분한지 검토하세요.')
    if len(actual)<=3 and sum(len(entry)<45 for entry in actual)>=2:
        warnings.append('짧은 확인 항목만으로는 저장 가치가 부족할 수 있습니다. 공식 근거에서 실제 확인 경로·세부 조건·해결 방법을 더 찾아보세요.')
    if actions == 0:
        warnings.append('실천·확인 방법을 안내하는 문장이 있는지 검토하세요.')
    if conditions == 0:
        warnings.append('적용 기간·대상·조건 등 중요한 제한사항이 있는지 확인하세요. 해당 정보가 없다면 만들어 넣지 마세요.')
    if any(len(t)>115 for t in actual):
        warnings.append('긴 정보 문장이 있습니다. 사실을 덜어내지 말고 카드 분할이나 원문 검토 후 문장 나누기를 고려하세요.')
    return {
      'version':'information_value_pilot12_v1',
      'card_roles':{'first_card':'VISUAL_HOOK','remaining_cards':'PRACTICAL_REFERENCE'},
      'status':'REVIEW_REQUIRED',
      'input_claims':len(expected),'displayed_claims':len(actual),
      'retained_all_input_claims':not missing,
      'input_omissions':missing,'additional_or_edited_copy':added,
      'evidence_is_verified':False,'user_edited':user_edited,
      'practical_signals':{'action_or_check':actions,'conditions_or_deadlines':conditions,
                           'where_to_check':paths,'numbers_or_dates':numeric},
      'warnings':warnings,
      'manual_checklist':[
        '첫 카드가 호기심을 일으키되 사실을 과장하지 않는지 확인',
        '2번 이후 카드가 실제 확인 방법·대상·조건을 충분히 안내하는지 확인',
        '원문 수치·기간·각주·예외 조건이 누락되지 않았는지 대조',
        '정보가 길면 자료를 삭제하지 말고 여러 카드로 분할',
        '모든 카드의 출처·기준일을 직접 검증한 뒤 게시',
      ],
      'external_api_calls':0,
    }
