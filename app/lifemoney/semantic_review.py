"""Pilot 8: narrowly scoped local paraphrase candidate and source-traceable edit hints.

No machine learning, embeddings, web requests, external API, entitlement inference or
semantic truth guarantees. A candidate is NOT evidence of factual entailment.
Auto-suggestions MUST NOT be applied silently. No publication approvals.
"""
from __future__ import annotations
import re
import unicodedata
from typing import Any

# Only meaning-preserving substitutions in short general consumer-information copy.
# Changing amounts, negation, obligations or eligibility is NEVER a synonym.
SYNONYM_PHRASES = (
    ('정기결제', '반복 결제'),
    ('정기 결제', '반복 결제'),
    ('매달', '매월'),
    ('점검해', '확인해'),
    ('점검하', '확인하'),
    ('살펴보', '확인하'),
)
CONTRADICTIONS = (
    ('무료', '유료'), ('가능', '불가'), ('이상', '미만'),
    ('이하', '초과'), ('포함', '제외'), ('필수', '선택'),
)
# These are not interchangeable meanings; if either side is asserted but the other
# lacks it, it is never safe to infer an equivalence by similarity score.
SENSITIVE = (
    '무료','유료','가능','불가','이상','이하','미만','초과','포함','제외',
    '필수','선택','전환','대상','신청','자격','한정','보장','환불',
    '않','없','못하','금지','제한','해지','취소','중단','실패',
)
GENERAL = {'합니다','하세요','입니다','있습니다','됩니다','확인','안내','내용','경우',
           '관련','서비스','해당','먼저','정리','필요','있다','제공'}


def normalized(text: str) -> str:
    value = ' '.join(unicodedata.normalize('NFKC', str(text)).casefold().split())
    for old, new in SYNONYM_PHRASES:
        value = value.replace(old, new)
    return value


def _stems(text: str) -> set[str]:
    text = normalized(text)
    items = set()
    for word in re.findall(r'[가-힣]{2,}', text):
        if word in GENERAL:
            continue
        root = re.sub(r'(에서부터|으로부터|으로는|에서는|까지는|이라는|들을|에서|에게|으로|으로|들을|의|을|를|은|는|이|가|에|도|과|와)$','',word)
        if len(root) >= 2 and root not in GENERAL:
            items.add(root)
    return items


def _sensitive_compatible(claim: str, excerpt: str) -> bool:
    c, s = normalized(claim), normalized(excerpt)
    if any((a in c and b in s) or (b in c and a in s) for a,b in CONTRADICTIONS):
        return False
    # One-syllable Korean negators are not captured by the longer-marker table.
    # Never merge '지원 안 됩니다' with '지원 됩니다' using lexical similarity.
    neg = re.compile(r'(?:^|\s)(?:안|못)(?=\s)|지\s*않|지\s*못')
    if bool(neg.search(c)) != bool(neg.search(s)):
        return False
    # Ignore purely stylistic synonyms; NEVER infer changes in conditions/polarity.
    return all((marker in c) == (marker in s) for marker in SENSITIVE)


def candidate(claim: str, sources: list[dict[str, Any]]) -> dict | None:
    """Find *review-only* near-paraphrases for claims WITHOUT digits.

    Strong (often exact after limited synonyms) matching, one sentence at a time.
    Domain semantics, inference, temporal truth, and eligibility are NOT verified.
    """
    if re.search(r'\d', claim):
        return None
    nc = normalized(claim)
    if len(nc) < 16:
        return None
    claim_terms = _stems(claim)
    if len(claim_terms) < 2:
        return None
    for source in sources:
        for sentence in re.split(r'(?<=[.!?。])\s+', source['_text']):
            sentence = sentence.strip()
            ns = normalized(sentence)
            if not 16 <= len(ns) <= 420:
                continue
            if re.search(r'\d', sentence) and re.search(r'\d',claim) is None:
                # A paraphrase may quietly omit essential dates/amounts; reject.
                continue
            if not _sensitive_compatible(claim,sentence):
                continue
            common = claim_terms.intersection(_stems(sentence))
            # Full canonical equality or high lexical overlap with ≥2 topical anchors.
            exact = nc == ns
            overlap = len(common)/max(1,len(claim_terms))
            if exact or (len(common) >= 3 and overlap >= 0.82 and abs(len(ns)-len(nc)) <= 30):
                return {'status':'PARAPHRASE_CANDIDATE_REVIEW_REQUIRED',
                        'url':source['url'], 'excerpt':sentence[:420],
                        'matched_topics':sorted(common),
                        'method':'restricted_synonym_or_lexical_overlap',
                        'semantic_truth_verified':False}
    return None


def suggest_single_numeric_typo(claim: str, sources: list[dict[str, Any]]) -> dict | None:
    """Propose a one-number correction while holding every other number constant.

    Dates/periods can appear alongside a count or price, but ALL period/date
    tokens must match exactly and a single count/price token may differ.
    Otherwise the WHOLE sentence (including conditions and qualifiers) must be
    identical after replacing numerals by placeholders. No automatic edits.
    """
    from .fact_verification import NUMERIC, _numeric_items, _normal

    claim_hits = list(NUMERIC.finditer(claim))
    claim_nums = _numeric_items(claim)
    if not claim_hits or len(claim_hits) != len(claim_nums):
        return None
    eligible_units = {'건', '명', '개', '원', '만 원', '만원', '억 원', '억원',
                      '%', '회', '배', '가구', '곳'}
    bare_claim = _normal(NUMERIC.sub('<<NUMBER>>', claim))
    matches = []
    for source in sources:
        for sentence in re.split(r'(?<=[.!?。])\s+', str(source['_text'])):
            sentence = sentence.strip()
            source_nums = _numeric_items(sentence)
            if len(source_nums) != len(claim_nums):
                continue
            if _normal(NUMERIC.sub('<<NUMBER>>', sentence)) != bare_claim:
                continue
            if not _sensitive_compatible(claim, sentence):
                continue
            # Every numeric position and unit must align, and precisely one
            # eligible numeric value may differ. Never propose date/period edits.
            if any(a['unit'] != b['unit'] for a, b in zip(claim_nums, source_nums)):
                continue
            diffs = [i for i, (a, b) in enumerate(zip(claim_nums, source_nums))
                     if a['token'] != b['token']]
            if len(diffs) != 1:
                continue
            idx = diffs[0]
            if claim_nums[idx]['unit'] not in eligible_units:
                continue
            matches.append((source_nums[idx]['token'], source['url'], sentence, idx))

    # Contradictory official sources: do not propose an arbitrary correction.
    if not matches or len({x[0] for x in matches}) != 1:
        return None
    replacement, url, excerpt, idx = matches[0]
    hit = claim_hits[idx]
    suggested = claim[:hit.start()] + replacement + claim[hit.end():]
    if suggested == claim:
        return None
    return {'type': 'SINGLE_NUMERIC_TYPO', 'original_claim': claim,
            'suggested_claim': suggested, 'source_url': url,
            'source_excerpt': excerpt[:420], 'old_token': claim_nums[idx]['token'],
            'proposed_token': replacement,
            'explanation': '기간·대상·나머지 숫자와 조건이 일치하고 통계 수치 한 곳만 달라 검토용 정정안을 제안합니다.',
            'requires_manual_approval': True, 'auto_applied': False,
            'verification_required_after_edit': True}
