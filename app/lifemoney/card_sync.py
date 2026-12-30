"""Pilot 11: auditable carousel copy synchronization. Local-only, no AI or network.

Editing slides changes copy and makes earlier source-verification stale.
All copy is unapproved; never assert correctness or publish-ready state.
"""
from __future__ import annotations
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import re

# Remove strictly slide-list markers from the start, not numbers used as facts.
_PREFIX = re.compile(r'^\s*(?:[①②③④]|(?:\(?[1-4]\)|0?[1-4][.)]))\s+(?=\S)')


def remove_display_number(text: str) -> str:
    """Strip presentation markers only. Preserve dates, percentages and actual numbers."""
    return _PREFIX.sub('', text.strip(), count=1)


def normalize_slide_cards(cards):
    """Returns copies, preserving source Topic and original authored data."""
    return [replace(card, bullets=[remove_display_number(b) for b in card.bullets]) for card in cards]


def card_copy_fingerprint(cards) -> str:
    payload=[asdict(card) for card in cards]
    return sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()


_KEYWORDS = (
    ('무료 체험', '#무료체험'), ('자동결제', '#자동결제'), ('자동 결제', '#자동결제'),
    ('정기결제', '#정기결제'), ('정기 결제', '#정기결제'), ('구독', '#구독관리'),
    ('해지', '#구독해지'), ('통신비', '#통신비'), ('고정비', '#고정비'),
    ('환불', '#환불'), ('소비자', '#소비자정보'), ('요금', '#요금관리'),
    ('할인', '#할인정보'), ('생활비', '#생활비'),
)


def card_hashtags(cards) -> str:
    text=' '.join([c.title+' '+' '.join(c.bullets) for c in cards])
    tags=['#생활경제','#생활정보']
    for keyword,tag in _KEYWORDS:
        if keyword in text and tag not in tags:
            tags.append(tag)
        if len(tags)>=6:break
    return ' '.join(tags)+'\n'


def build_card_claims(topic, cards):
    """Make a fact-check input from what is actually visible on cards.

    Includes non-hook bullet texts, excluding decorative label/footer.
    The renderer's numbered markers are never claims.
    """
    from .core import Topic
    bullets=[]
    # Every factual-looking card title (including hook) is separately reviewable.
    for card in cards:
        if re.search(r'\d+(?:[,.]\d+)*\s*(?:년|월|일|%|원|건|명|개|개월|회|배|km|kg|가구|곳)',card.title):
            bullets.append(card.title)
        if card.role=='hook':continue
        bullets.extend(remove_display_number(b) for b in card.bullets if b.strip())
    if not bullets:
        bullets=[remove_display_number(b) for c in cards for b in c.bullets if b.strip()]
    if not bullets:
        raise ValueError('재대조할 카드 문구가 없습니다.')
    return (Topic(topic.title,bullets[:3],list(topic.sources),topic.kind,topic.demo),
            '\n'.join(bullets[3:]))


def write_card_evidence_report(folder: Path, report: dict, copy_hash: str):
    """Save a card-specific review report, never grant publishing approval."""
    out=Path(folder)
    mpath=out/'carousel_metadata.json'
    meta=json.loads(mpath.read_text(encoding='utf-8'))
    if card_copy_fingerprint_from_dicts(meta['cards']) != copy_hash:
        raise ValueError('조회 중 카드가 바뀌어 원문 대조를 폐기했습니다.')
    name='card_fact_evidence_report.json'
    report=dict(report)
    report['card_copy_fingerprint']=copy_hash
    report['publication_approved']=False
    p=out/name
    tmp=p.with_name(p.name+'.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(p)
    verification=meta.setdefault('verification',{})
    verification.update(card_evidence_report=name,card_evidence_result=report.get('result','BLOCK'),
                        requires_reverification=False,automated_fact_check=False,manual_approval=False)
    meta['publish_ready']=False
    temp=mpath.with_name(mpath.name+'.tmp')
    temp.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(mpath)
    return p


def card_copy_fingerprint_from_dicts(cards: list[dict]) -> str:
    return sha256(json.dumps(cards,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()
