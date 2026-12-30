"""Pilot 10: conservative offline editorial suggestions from cited source passages.

Never invents facts, numbers or dates; never treats an edit as verified truth.
The original official source sentence is always retained for side-by-side review.
No AI, network, billing or publication functions here.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from hashlib import sha256
import re
import unicodedata

# Only decorative opening marks; retain text/footnote marks within sentences.
_START_BULLET = re.compile(r'^\s*(?:(?:또한|아울러)\s+)?[▲▶◆▸•]\s*')
# Remove lead-in connectors ONLY when directly before a presentation bullet.
_NOISE_SPACING = re.compile(r'\s+')
_FOOTNOTE = re.compile(r'(?<!\w)(?:\d[\d,.]*\s*(?:건|명|원|%|회|곳|가구))\s*[*＊]')
_NUMTOKEN = re.compile(r'\d+(?:[,.]\d+)*\s*(?:년|월|일|분기|건|명|개|%|원|회|곳|가구|억|만)?')
_UNSAFE_TAIL = re.compile(r'다만|그러나|단,|예외|제외|주의|반면|그런데|한편|유의')
_DENSE_STATS = re.compile(r'\d+(?:[.,]\d+)?\s*%')
_LONG_CLAUSE = re.compile(r'^(세부 피해 유형별로는\s*.+?로 가장 많았)고,\s*이어\s*.+$')


@dataclass(frozen=True)
class EditorialItem:
    original: str
    suggested: str
    method: str
    notes: tuple[str, ...]
    original_sha256: str
    requires_human_review: bool = True


def _normalized(text: str) -> str:
    return _NOISE_SPACING.sub(' ', unicodedata.normalize('NFKC', text)).strip()


def _numeric_tokens(text: str) -> list[str]:
    # Preserves numeric values and units; not a full Korean numerical semantic parser.
    return [_normalized(x) for x in _NUMTOKEN.findall(text)]


def edit_official_sentence(original: str, *, max_chars: int = 140) -> EditorialItem:
    """Safe, inspectable candidate editing. Never silently delete qualifiers/footnotes."""
    src = _normalized(original)
    proposed = src
    edits=[]
    notes=[]
    after_bullet = _START_BULLET.sub('', proposed)
    if after_bullet != proposed:
        proposed=after_bullet
        edits.append('문장 맨 앞 편집용 글머리표 정리')

    if _FOOTNOTE.search(src):
        notes.append('원문 숫자 뒤 각주(*)가 있습니다. 뜻과 범위를 확인할 때까지 별표를 제거하지 마세요.')

    # Very narrow transformation of an explicitly ranked, long list:
    # the first item remains a qualified top-ranked item; remaining omitted statistics
    # are reported as an omission and must be inspected by a human.
    if len(proposed)>max_chars:
        long_match=_LONG_CLAUSE.match(proposed)
        if long_match and not _UNSAFE_TAIL.search(proposed):
            short=long_match.group(1)+'습니다.'
            if len(short)<=max_chars and _numeric_tokens(short)==_numeric_tokens(proposed[:len(long_match.group(1))]):
                proposed=short
                edits.append('명시된 피해유형 1순위만 짧게 제시')
                notes.append('긴 통계 목록 중 첫 항목만 옮겼습니다. 생략된 나머지 항목과 범위는 원문에서 확인하세요.')
        if len(proposed)>max_chars:
            notes.append(f'장문 {len(proposed)}자: 카드에서 잘리지 않는지 확인하고, 조건을 훼손하지 않는 범위에서 수동 편집하세요.')

    # Explicitly recognized consumer advisory sentence, not a generic paraphraser.
    # Retain the condition, the alternative ('또는') and the original recommendation.
    advisory=('무료 체험 기간 종료 후 정기 결제로 자동 전환되는 경우에 대비해 '
              '서비스 해지 방법 또는 고객센터 연락처 등을 사전에 확인해 둘 것을 강조했다.')
    if proposed==advisory:
        proposed=('무료 체험 기간 종료 후 정기 결제로 자동 전환되는 경우에 대비해 '
                  '서비스 해지 방법 또는 고객센터 연락처 등을 미리 확인하세요.')
        edits.append('소비자 안내 문장을 행동 문장으로 전환 (한정된 정형 문구)')
        notes.append('원문은 기관의 권고를 서술합니다. 명령·의무로 해석되지 않도록 게시 전 확인하세요.')

    if len(_DENSE_STATS.findall(proposed))>=3:
        notes.append('숫자·비율이 3개 이상 포함됐습니다. 한 카드에 모두 넣기보다 원문을 검토해 분리하세요.')

    # Never allow added numeric tokens, changed dates or number values via this editor.
    src_numbers=_numeric_tokens(src)
    dst_numbers=_numeric_tokens(proposed)
    remaining=src_numbers.copy()
    valid=True
    for value in dst_numbers:
        if value in remaining:
            remaining.remove(value)
        else:
            valid=False
            break
    if not valid:
        proposed=src
        notes.append('숫자·단위의 변경이 감지돼 편집을 취소했습니다.')
        edits=[]

    if any(t in proposed and t not in src for t in ('할인','무료','의무','보장','무조건')):
        proposed=src
        notes.append('지원하지 않는 새 주장 발생 가능성으로 편집을 취소했습니다.')
        edits=[]

    return EditorialItem(original=src, suggested=proposed,
                         method=', '.join(edits) if edits else '원문 유지',
                         notes=tuple(notes), original_sha256=sha256(src.encode('utf-8')).hexdigest())


def build_editorial_bundle(original_points: list[str], *, max_chars: int = 140) -> dict:
    """Return display/consent-ready suggestions and an auditable before/after list."""
    if len(original_points)!=3 or any(not isinstance(p,str) or not p.strip() for p in original_points):
        raise ValueError('완전한 공식 문장 3개가 없어서 편집하지 않았습니다.')
    items=[edit_official_sentence(p,max_chars=max_chars) for p in original_points]
    return {
        'version':'conservative_editor_pilot10_v1',
        'points':[i.suggested for i in items],
        'edits':[asdict(i) for i in items],
        'review_required':True,
        'approval_to_publish':False,
        'automatic_fact_verification':False,
        'paid_api_calls':0,
        'network_calls':0,
        'notice':'원문 표기를 정리한 편집 후보입니다. 생략·각주·숫자는 원문과 사람이 확인한 뒤 다시 대조해야 합니다.'
    }
