"""Conservative, offline editorial preflight for Instagram carousel copy.

No API calls. This module does *not* determine whether claims are true, current,
legal, or useful to a particular audience. The quality report is review guidance.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
import re
import unicodedata


@dataclass(frozen=True)
class EditorialFinding:
    severity: str             # BLOCK, WARN, INFO
    code: str
    message: str
    locations: tuple[str, ...] = ()


def _clean(value: str) -> str:
    value = unicodedata.normalize('NFKC', str(value)).lower()
    return re.sub(r'[^0-9a-z가-힣]', '', value)


def _near_duplicate(left: str, right: str) -> tuple[bool, bool]:
    """Strictly duplicate or nearly rephrased, not merely same subject matter.

    Return (block, suspicious). Because Korean tokenization is unavailable in
    offline mode, conservative thresholds avoid treating related advice as
    duplicate facts. User must assess the suspicious matches manually.
    """
    a, b = _clean(left), _clean(right)
    if not a or not b:
        return False, False
    if a == b:
        return True, True
    if min(len(a), len(b)) < 18:
        return False, False
    similarity = SequenceMatcher(None, a, b, autojunk=False).ratio()
    shorter, longer = sorted((a, b), key=len)
    # A rephrasing with tiny additions is a duplicate; a detailed expansion
    # of a short principle is not automatically called a duplicate.
    close_extension = (shorter in longer and len(longer) - len(shorter) <= 9)
    return similarity >= 0.9 or close_extension, similarity >= 0.76


def examine_statements(points: list[str], details: list[str]) -> list[EditorialFinding]:
    rows = [(f'핵심 {i}', value.strip()) for i, value in enumerate(points[:3], 1) if value.strip()]
    rows += [(f'추가 {i}', value.strip()) for i, value in enumerate(details, 1) if value.strip()]
    findings = []
    for i, (name, text) in enumerate(rows):
        if len(text) > 115:
            findings.append(EditorialFinding('WARN', 'LONG_PARAGRAPH',
                '한 카드에서 읽기 긴 문장입니다. 두 개의 짧은 문장으로 나누어 보세요.', (name,)))
        for other, earlier in rows[:i]:
            block, suspect = _near_duplicate(earlier, text)
            if block:
                findings.append(EditorialFinding('BLOCK','NEAR_DUPLICATE',
                    '거의 같은 정보가 반복됩니다. 두 내용을 합치거나 서로 다른 사실로 교체해 주세요.',
                    (other, name)))
            elif suspect:
                findings.append(EditorialFinding('WARN','POSSIBLE_OVERLAP',
                    '유사한 표현입니다. 새로운 조건·방법 등 별도 정보가 있는지 직접 확인해 주세요.',
                    (other, name)))
    return findings


def evaluate_carousel(topic, cards: list, opts, validation_status: str) -> dict:
    """Human-review checklist and transparent machine-readable findings."""
    details = [v.strip() for v in opts.detail_text.splitlines() if v.strip()]
    findings = examine_statements(topic.points, details)
    facts = []
    for i, card in enumerate(cards):
        if card.role != 'hook':
            for bullet in card.bullets:
                facts.append((f'{i + 1}장', bullet))
        if len(card.title) > 38:
            findings.append(EditorialFinding('WARN','LONG_TITLE',
                '카드 제목이 깁니다. 모바일 미리보기에서 읽기 쉬운지 확인해 주세요.', (f'{i + 1}장',)))
        if card.role != 'hook' and len(card.bullets) == 0:
            findings.append(EditorialFinding('BLOCK','EMPTY_INFO',
                '정보 카드에 실제 본문이 없습니다.', (f'{i + 1}장',)))
    for i, (place, text) in enumerate(facts):
        for earlier_place, earlier in facts[:i]:
            block, suspect = _near_duplicate(earlier, text)
            # Duplicate *displayed* facts warrant a warning even when the
            # source input has already been checked; no silent rewriting.
            if block or suspect:
                findings.append(EditorialFinding('BLOCK' if block else 'WARN','REPEATED_CARD_COPY',
                    '여러 카드에서 같은 설명이 반복됩니다. 서로 다른 정보를 전달하는지 확인해 주세요.'
                    if block else '여러 카드에서 비슷한 설명이 반복됩니다. 서로 다른 정보를 전달하는지 확인해 주세요.',
                    (earlier_place, place)))
    # Metadata deliberately distinguishes source URLs from actual verification.
    if validation_status in ('DEMO', 'WARN'):
        findings.append(EditorialFinding('INFO','SOURCE_NOT_VERIFIED',
            '출처 URL 입력 여부와 관계없이 원문 대조·최신성 검증은 수행하지 않았습니다.'))
    if not opts.series_name.strip() and not opts.next_topic.strip():
        findings.append(EditorialFinding('INFO','NO_SERIES',
            '후속 시리즈가 정해지면 재방문 동기를 안내할 수 있습니다. 없는 후속편을 예고하지 마세요.'))
    seen = set(); unique=[]
    for finding in findings:
        key=(finding.severity, finding.code, finding.locations)
        if key not in seen:
            unique.append(finding); seen.add(key)
    counts={key:sum(x.severity==key for x in unique) for key in ('BLOCK','WARN','INFO')}
    return {
        'version':'editorial_preflight_v1',
        'result':'BLOCK' if counts['BLOCK'] else 'REVIEW_REQUIRED',
        'counts':counts,
        'findings':[asdict(x) for x in unique],
        'user_review_checklist':[
            '사실·숫자·혜택·정책의 원문과 기준일 직접 확인',
            '스마트폰에서 카드별 글자 크기·잘림·겹침 확인',
            '첫 장의 질문을 후속 카드에서 실제로 해결하는지 확인',
            '정보를 억지로 늘리거나 같은 내용을 재포장하지 않았는지 확인',
            '팔로우·저장을 과도하게 요구하지 않는지 확인',
        ],
        'automatic_fact_verification':False,
        'external_api_calls':0,
    }


def reject_confident_duplicates(points: list[str], detail_text: str):
    details=[x.strip() for x in detail_text.splitlines() if x.strip()]
    for finding in examine_statements(points, details):
        if finding.severity=='BLOCK':
            raise ValueError('중복 정보 차단: '+ ', '.join(finding.locations)+' — '+finding.message)
