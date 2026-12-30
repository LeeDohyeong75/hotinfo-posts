"""Bounded, literal procedure groups from existing HTML blocks; no network or AI.

Groups must exist contiguously in the same source snapshot. Only a group with
an explicit cancellation action and all following instruction sentences fits
the existing 140-character card limit. Longer groups remain for manual review.
"""
import re
from hashlib import sha256

MAX_QUOTE = 140
TOPIC = re.compile(r'구독|무료\s*체험|정기\s*결제|자동\s*결제')
HEADING = re.compile(r'(?:구독|정기\s*결제).*취소(?:하기|하는\s*방법|\s*방법)$')
BOUNDARY = re.compile(r'(?:하기|되나요[?？]?|방법|유형|없는\s*경우|확인\s*사항|알아보기|필요하신가요[?？]?)$')
INSTRUCTION = re.compile(r'(?:탭|클릭|선택|이동|실행|로그인|스크롤)(?:합니다|하세요|하십시오|해\s*주세요)|엽니다|누릅니다|누르세요|따릅니다|따르세요')
TERMINAL = re.compile(r"(?:구독|정기\s*결제)\s*취소[’'\"」]?\s*(?:를|을)?\s*(?:탭|클릭|선택|누르)")
NOISE = re.compile(r'관련\s*리소스|AI\s*번역|번역된\s*콘텐츠|기기\s*유형|도움이\s*되었습니까')


def normalized(value):
    return ' '.join(str(value).split())


def _compact_positions(text):
    positions = [i for i, char in enumerate(text) if not char.isspace()]
    return ''.join(text[i] for i in positions), positions


def _source_section(heading, section, full, compact_full, positions):
    """Resolve whitespace-only HTML differences into literal snapshot slices.

    The legacy flat reader adds spaces at inline tags, while its block reader
    joins adjacent text nodes. Match all non-whitespace characters contiguously;
    never rewrite either the quoted text or its parent to make a match pass.
    """
    compact_heading = ''.join(heading.split())
    wanted = compact_heading + ''.join(''.join(section).split())
    start = compact_full.find(wanted)
    if start < 0:
        return None
    end = positions[start + len(wanted) - 1] + 1
    heading_end = positions[start + len(compact_heading) - 1] + 1
    body_start = positions[start + len(compact_heading)]
    return (full[body_start:end], full[positions[start]:end],
            full[positions[start]:heading_end])


def _sentence_spans(text):
    """Return offsets, not rewritten strings, so evidence stays byte-for-byte text."""
    start = 0
    for match in re.finditer(r'(?<=[.!?。])\s+', text):
        yield start, match.start(), text[start:match.start()]
        start = match.end()
    if start < len(text):
        yield start, len(text), text[start:]


def procedure_groups(page, topic, stats):
    if not TOPIC.search(topic):
        return []
    full = normalized(page.get('text', ''))
    compact_full, positions = _compact_positions(full)
    blocks = [normalized(x) for x in (page.get('structured_blocks') or [])[:3000]]
    groups = []
    for i, heading in enumerate(blocks):
        if not 5 <= len(heading) <= 90 or not HEADING.search(heading) or NOISE.search(heading):
            continue
        if re.search(r'[.!。]', heading.replace('play.google.com', '')):
            continue
        section = []
        bounded = False
        for block in blocks[i + 1:i + 25]:
            if not block:
                continue
            if (len(block) < 100 and BOUNDARY.search(block)) or NOISE.search(block):
                bounded = True
                break
            section.append(block)
        else:
            bounded = i + 25 >= len(blocks)
        if not bounded or not section:
            continue
        aligned = _source_section(heading, section, full, compact_full, positions)
        if aligned is None:
            stats['procedure_trace_mismatch'] = stats.get('procedure_trace_mismatch', 0) + 1
            continue
        body, parent, source_heading = aligned
        spans = list(_sentence_spans(body))
        instructions = [(a, b, s) for a, b, s in spans if INSTRUCTION.search(s)]
        if len(instructions) < 2 or not any(TERMINAL.search(s) for _, _, s in instructions):
            continue
        start, end = instructions[0][0], instructions[-1][1]
        quote = body[start:end]
        # Conditions before the route must remain in the quote when present.
        # A media accessibility note is not a condition on cancellation.
        # Keep actual qualifiers, including any text between them and the route.
        qualifier_starts = []
        for a, b, sentence in spans:
            if b > start:
                break
            media_note = bool(re.search(r'오디오\s*설명.{0,30}동영상.{0,12}경우', sentence))
            if (not media_note
                    and re.search(r'경우|선불|약정|(?:인도|브라질)|에\s*한해', sentence)):
                qualifier_starts.append(a)
        if qualifier_starts:
            start = min(qualifier_starts)
            quote = body[start:end]
        # Never discard a consequential condition after the last action to fit.
        after = body[end:].strip()
        if re.search(r'해야\s*(?:합니다|한다)|않으면|필수|에\s*한해|경우에만', after):
            quote = body[start:]
        if len(quote) > MAX_QUOTE:
            stats['procedure_overlong'] = stats.get('procedure_overlong', 0) + 1
            continue
        if len(quote) < 35 or quote not in full:
            continue
        groups.append((quote, parent, source_heading))
    return groups


def enrich_candidates(page, topic, source_id, pool, stats):
    if not TOPIC.search(topic):
        return pool
    from .candidate_quality import evaluate
    full = normalized(page.get('text', ''))
    groups = procedure_groups(page, topic, stats)
    new_rows = []
    for quote, parent, heading in groups:
        assessment = evaluate(quote, parent, full, topic, context=heading)
        if not assessment['eligible']:
            continue
        trace = {'source_id': source_id, 'source_url': page['url'],
                 'source_snapshot_sha256': page.get('sha256', sha256(page['text'].encode()).hexdigest()),
                 'retrieved_at': page.get('retrieved_at', ''),
                 'original': quote, 'parent_original': parent,
                 'html_heading_context': heading}
        new_rows.append({**trace, **assessment, 'heading': heading,
                         'procedure_group': True, 'role': 'method',
                         'automatically_verified': False,
                         'merged_evidence': [trace], 'merge_reasons': []})
    # A full group replaces its isolated substeps, while retaining conditions
    # and independent warnings that do not form part of the procedure itself.
    pool = [c for c in pool if not any(c['original'] in r['original'] for r in new_rows)]
    blocks = {normalized(x) for x in page.get('structured_blocks', [])}
    headings = [x for x in blocks if 5 <= len(x) <= 90 and HEADING.search(x)]
    # Do not prefer a longer containment duplicate that merely prepends a
    # structural heading to a clean warning or paragraph.
    pool = [c for c in pool if not any(c['original'].startswith(h + ' ') for h in headings)]
    # For equally ranked duplicates, prefer the clean HTML paragraph over a
    # flattened sentence that also includes the preceding navigation heading.
    pool.sort(key=lambda c: c['original'] not in blocks)
    if page['url'].startswith('https://support.apple.com/'):
        for candidate in pool:
            if candidate['heading'] == '체험 구독 취소 시점':
                candidate['heading'] = 'Apple 체험 구독 취소 시점'
                candidate['additional_checks'].append('Apple 구독 안내의 조건입니다. 다른 결제 제공자에게 일반화하지 마세요.')
    stats['procedure_groups'] = len(new_rows)
    return new_rows + pool
