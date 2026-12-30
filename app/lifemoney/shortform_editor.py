"""LifeMoney Pilot 21 short-form editorial: source-bound, deterministic, offline.

A narrowly supported consumer advisory is transformed into short action scenes,
only if each source point contains the requisite claim/qualification. Unrecognized
material is deliberately left to the existing composer. This is NOT fact verification.
Approved LifeMoney 001 cards/shorts use a separate, protected route.
"""
from __future__ import annotations

import re
from .core import Scene

EDITOR_VERSION='source_bound_subscription_v1'


def is_subscription_title(title: str) -> bool:
    text=re.sub(r'\s+', ' ', str(title))
    return ('무료 체험' in text and ('자동결제' in text or '자동 결제' in text))


def subscription_hook(title: str) -> str | None:
    """A question paraphrasing only what the user's title already asserts."""
    if not is_subscription_title(title):
        return None
    return '무료 체험 후…\n자동결제?'


def _supported_points(points: list[str]) -> bool:
    """No templates on missing or reordered evidence, or on explicit exceptions."""
    if len(points)<3: return False
    a,b,c=[' '.join(p.split()) for p in points[:3]]
    if any(re.search(r'\b(?:다만|단,|예외|제외|한편|그러나)\b',p) for p in (a,b,c)):
        return False
    return (all(k in a for k in ('무료 체험','이벤트','현혹되지'))
        and any(k in a for k in ('쿠폰','포인트'))
        and all(k in b for k in ('무료 체험 기간','결제 수단','유의사항','확인'))
        and all(k in c for k in ('무료 체험 기간 종료 후','정기 결제','자동 전환','해지 방법','고객센터 연락처'))
        and '또는' in c)


def build_subscription_shortform(topic):
    """Return 8 complete, traceable scenes, or None if not safely supported.

    This is *editorial condensation* after the user's source-copy selection.
    Avoid source-independent facts, numeric claims, money figures and promises.
    Original unedited points remain preserved in plan.topic.points and the plan JSON.
    """
    if not is_subscription_title(topic.title) or not _supported_points(topic.points):
        return None
    # Only apply this fixed editorial template to the specific KCA advisory used
    # by the source-draft workflow; URLs alone are NOT proof of verification.
    if not any(re.match(r'^https://(?:www\.)?kca\.go\.kr/', str(u)) for u in topic.sources):
        return None
    return [
        Scene('시작','무료 체험 후… 자동결제?',
              '무료 체험 뒤 자동결제? 미리 확인할 점이 있어요.','question'),
        Scene('주의','무료 혜택에 현혹되지 않기',
              '무료 체험, 쿠폰, 포인트 이벤트. 혜택만 보고 판단하지 마세요.','caution'),
        Scene('조건','이벤트 유의사항 확인',
              '무료 체험 이벤트의 유의사항부터 확인하세요.','checklist'),
        Scene('기간','무료 체험 종료일 확인',
              '무료 체험 기간이 언제 끝나는지 확인하세요.','calendar'),
        Scene('결제','결제 수단 등록 조건 확인',
              '결제 수단을 먼저 등록해야 한다면, 조건을 살펴보세요.','checklist'),
        Scene('전환','정기결제 자동 전환 확인',
              '체험 종료 후 정기결제로 자동 전환되는 조건인지 확인하세요.','caution'),
        Scene('해지','해지 방법 또는 고객센터',
              '해지 방법 또는 고객센터 연락처를 미리 확인하세요.','search'),
        Scene('정리','종료일·결제 조건·해지 방법',
              '체험 종료일, 결제 조건, 해지 방법을 확인하고 저장해 두세요.','summary'),
    ]


# P5: conservative multi-topic structure; this is an editorial transformation,
# never an online verification or an approval to publish.
EXPENSE_TOPICS={
    '통신비': ('통신비', '통신비, 확인할 3가지'),
    '보험료': ('보험료', '보험료, 확인할 3가지'),
    '생활요금': ('생활요금', '생활요금, 확인할 3가지'),
    '공과금': ('공과금', '공과금, 확인할 3가지'),
}


def build_expense_shortform(topic):
    """Keep each of 3 source statements verbatim, with a brief nonfactual intro.

    Gate deliberately refuses long, ambiguous, unsupported and complex inputs.
    Longer inputs continue through the original compositor (no facts are lost).
    """
    title=' '.join(str(topic.title).split())
    name=next((key for key in EXPENSE_TOPICS if key in title),None)
    if name is None or len(topic.points)<3 or not topic.sources:
        return None
    if not any(re.match(r'^https://[^\s/]+(?:/|$)',str(u)) for u in topic.sources):
        return None
    points=[str(p).strip() for p in topic.points[:3]]
    # Avoid reshaping if an advisory has exceptions, conditions split across
    # sentences, or source quotes that are too long for on-screen legibility.
    if any(not (8<=len(p)<=66) or '\n' in p for p in points):
        return None
    if any(re.search(r'(^|[\s,])(?:다만|단,|예외|제외|한편|그러나|반면)(?:[\s,]|$)',p) for p in points):
        return None
    if len(set(re.sub(r'\s+','',p) for p in points))!=3:
        return None
    scenes=[Scene('시작',EXPENSE_TOPICS[name][1],
                  f'{name}, 확인할 세 가지를 살펴보세요.','question')]
    for index,p in enumerate(points,1):
        # A headline is an index, not a paraphrased factual assertion;
        # the complete supplied point is repeated verbatim as narration.
        scenes.append(Scene(f'{index}번 확인', f'{name} 점검 {index}',p,'checklist'))
    scenes.append(Scene('정리','원문·적용 조건 확인',
                        '원문과 적용 조건을 확인한 뒤 필요한 정보를 저장하세요.','summary'))
    return scenes
