"""Local Instagram carousel generator. No network or TTS calls.

Existing v0.1.2 shorts/audio renderer and SQLite schema remain unchanged.
All results are REVIEW_REQUIRED or DEMO, never publish-ready.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from math import ceil
from datetime import datetime
import json
from pathlib import Path
import re
import uuid
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from .core import Topic, verify_structure
from .carousel_quality import evaluate_carousel, reject_confident_duplicates
from .graphics import font, width
from .card_sync import normalize_slide_cards, card_hashtags, card_copy_fingerprint
from .content_value import (information_pages, overly_dense, supplied_items, report_information_value)

SIZE = (1080, 1350)
MODES = ('auto', 'loss', 'solution', 'curiosity', 'custom')
THEMES = ('경제뉴스형', '생활정보형', '정책안내형')
COLORS = {
    '경제뉴스형': {'bg':'#F0F5F6', 'ink':'#102439', 'accent':'#00796E', 'soft':'#D8F2EC'},
    '생활정보형': {'bg':'#F7F5EC', 'ink':'#25364C', 'accent':'#176F9D', 'soft':'#DDEDF7'},
    '정책안내형': {'bg':'#F3F1FA', 'ink':'#2F2950', 'accent':'#6944B1', 'soft':'#E4DCF8'},
}

@dataclass
class CarouselOptions:
    count: int = 3
    hook_mode: str = 'auto'
    custom_hook: str = ''
    theme: str = '생활정보형'
    image_format: str = 'PNG'
    detail_text: str = ''  # Verified extra facts, one claim/step per line; used only for 4-6 cards.
    series_name: str = ''  # Optional user-provided series identity, not a factual claim.
    next_topic: str = ''   # Optional planned next episode; never generated or promised automatically.
    selection_mode: str = 'manual'  # auto determines count from supplied facts; backward-compatible default.

    def validate(self):
        if self.count not in (1, 2, 3, 4, 5, 6): raise ValueError('카드 수는 1~6장 중 하나여야 합니다.')
        if self.selection_mode not in ('manual','auto'): raise ValueError('카드 구성 방식이 잘못되었습니다.')
        if self.hook_mode not in MODES: raise ValueError('지원하지 않는 훅 유형입니다.')
        if self.theme not in THEMES: raise ValueError('지원하지 않는 디자인 유형입니다.')
        if self.image_format.upper() not in ('PNG', 'JPG'): raise ValueError('이미지 형식은 PNG 또는 JPG만 지원합니다.')
        if self.hook_mode == 'custom' and not self.custom_hook.strip():
            raise ValueError('직접 입력 훅을 작성해 주세요.')
        if len(self.series_name)>55 or len(self.next_topic)>100:
            raise ValueError('시리즈명 또는 다음 편 제목이 너무 깁니다.')
        details=[x.strip() for x in self.detail_text.splitlines() if x.strip()]
        if self.count==2 and len(details)>4:
            raise ValueError('2장 실속형의 상세 정보는 최대 4줄까지 입력할 수 있습니다.')
        if any(len(x)>240 for x in details):
            raise ValueError('심화 정보는 한 줄 240자 이하로 작성해 주세요.')
        required={4:3,5:4,6:6}.get(self.count,0)
        if len(details)<required:
            raise ValueError(f'{self.count}장 심화형에는 검토한 추가 정보 {required}줄 이상이 필요합니다. 정보 없이 장수를 늘리지 않습니다.')


@dataclass(frozen=True)
class AutoRecommendation:
    count: int
    format_name: str
    reason: str
    extra_facts: int
    policy: str = 'local_rules_v1'
    verified: bool = False


def recommend_card_count(topic: Topic, detail_text: str = '') -> AutoRecommendation:
    """Choose 2..6 slides from GIVEN facts, not from model guesses or network retrieval.

    This is a transparent structural heuristic, NOT a semantic fact checker.
    Deep content must contain additional distinct user-supplied statements.
    """
    points = [x.strip() for x in topic.points if x.strip()]
    if len(points) < 3:
        raise ValueError('자동 분석에도 기본 핵심 정보 3줄이 필요합니다.')
    details = [x.strip() for x in detail_text.splitlines() if x.strip()]
    if any(len(t)>240 for t in details):
        raise ValueError('추가 정보는 한 줄 240자 이하로 작성해 주세요.')
    if len(details)>6:
        raise ValueError('추가 정보가 6개를 초과했습니다. 콘텐츠를 두 편으로 나누거나 6개 이하로 정리해 주세요.')
    def normalized(s):
        return re.sub(r'[^\w]', '', s).lower()
    together = [normalized(x) for x in points[:3]+details]
    if len(together)!=len(set(together)):
        raise ValueError('핵심 내용과 추가 정보에 중복 문장이 있습니다. 중복을 정리해 주세요.')
    reject_confident_duplicates(points[:3], detail_text)
    num=len(details)
    if num <= 1:
        count=3 if overly_dense(points[:3], detail_text) else 2
        why=('정보가 길어서 내용을 생략하지 않고 정보 카드를 두 장으로 나눕니다.'
             if count==3 else '핵심 정보를 한 장에서 읽을 수 있어 2장으로 충분합니다.')
    elif num==2:
        count=3
        why='추가로 설명할 내용 두 항목이 있어 실천 안내를 별도 카드로 분리합니다.'
    elif num==3:
        count=4
        why='독립된 추가 정보 세 항목을 방법·실천 카드에 나누어 담습니다.'
    elif num in (4,5):
        count=5
        why='정보가 여러 단계로 구성되어 조건·실천 정보를 나누어 보여줍니다.'
    else:
        count=6
        why='추가 정보 여섯 항목을 방법·주의·점검표·실천으로 구분합니다.'
    # Higher information density earns more pages, never fewer facts.
    claims=supplied_items(points[:3],detail_text)
    required_info_pages=max(1,ceil(sum(len(c) for c in claims)/240))
    if required_info_pages>count-1:
        count=min(6,len(claims)+1,required_info_pages+1)
        why='제공된 원고가 길어 정보를 삭제하지 않고 추가 정보 카드에 분산합니다.'
    if sum(len(c) for c in claims)>900 and count==6:
        # Actual renderer may still reject a long individual fact; no silent clipping.
        why+=' 긴 문장의 실제 잘림 여부는 별도 점검이 필요합니다.'
    return AutoRecommendation(count, '실속형' if count<=3 else '심화형', why, num)


def resolve_auto_options(topic: Topic, opts: CarouselOptions) -> tuple[CarouselOptions, AutoRecommendation | None]:
    if opts.selection_mode != 'auto':
        opts.validate()
        return opts, None
    recommended = recommend_card_count(topic, opts.detail_text)
    chosen=replace(opts,count=recommended.count)
    chosen.validate()
    return chosen,recommended


@dataclass
class Card:
    role: str
    title: str
    bullets: list[str] = field(default_factory=list)
    footnote: str = ''


def hook_candidates(title: str) -> dict[str,str]:
    subject = title.split(',')[0].split('—')[0].strip().rstrip('.?!')
    if len(subject)>36: subject = title[:36].rsplit(' ',1)[0].strip() or title[:36]
    return {
        'loss': f'{subject}, 놓친 부분은 없나요?',
        'solution': f'{subject}, 오늘부터 점검해 보세요',
        'curiosity': f'{subject}, 어디부터 확인할까요?',
    }


def choose_hook(topic: Topic, opts: CarouselOptions) -> tuple[str,str]:
    candidates=hook_candidates(topic.title)
    if opts.hook_mode=='custom':return opts.custom_hook.strip(),'custom'
    if opts.hook_mode!='auto':return candidates[opts.hook_mode],opts.hook_mode
    # Source-neutral curiosity cover only for an explicitly named subscription topic.
    from .shortform_editor import subscription_hook
    safe_hook=subscription_hook(topic.title)
    if safe_hook is not None:
        return safe_hook,'curiosity'
    # Deterministic, auditable heuristic. NOT an AI API recommendation.
    scored=sorted((len(v), key, v) for key,v in candidates.items())
    return scored[0][2],scored[0][1]


def build_cards(topic: Topic, opts: CarouselOptions) -> tuple[list[Card],str]:
    """Fact-grounded composition. Additional cards require additional supplied facts."""
    opts, _ = resolve_auto_options(topic,opts)
    reject_confident_duplicates(topic.points[:3], opts.detail_text)
    points=[p.strip() for p in topic.points if p.strip()]
    if len(points)<3:raise ValueError('캐러셀 제작에는 핵심 정보 3줄이 필요합니다.')
    if opts.count>=4:
        items=points[:3]+[x.strip() for x in opts.detail_text.splitlines() if x.strip()]
        normalized=[re.sub(r'[^\w]', '', x).lower() for x in items]
        if len(normalized)!=len(set(normalized)):
            raise ValueError('핵심 정보와 심화 정보가 중복됩니다. 장수를 늘리기 전에 서로 다른 내용을 입력해 주세요.')
    hook,selected=choose_hook(topic,opts)
    series_note = f'시리즈: {opts.series_name.strip()}' if opts.series_name.strip() else ''
    if opts.count==1:
        return [Card('single', topic.title, points[:3], series_note or '한 장 요약 · 적용 조건을 확인하세요')], selected
    # 1장 is the visual hook; EVERY given claim belongs to 2장 onward.
    # No bullet silently disappears when information is too long for a preset count.
    pages=information_pages(points[:3], opts.detail_text, opts.count)
    if opts.count==2:
        return [Card('hook',hook,[topic.title]),
                Card('text_info','바로 확인할 핵심 정보',pages[0],
                     series_note or '저장 후 필요할 때 다시 확인하세요')], selected
    role_names = {
      3:[('information','핵심 정보부터 확인하세요'), ('action','추가로 확인할 정보')],
      4:[('information','핵심 정보'),('method','자세히 살펴볼 내용'),('action','놓치지 말아야 할 정보')],
      5:[('information','핵심 정보'),('method','구체적인 확인 사항'),
         ('caution','추가로 알아둘 내용'),('action','마지막으로 점검하세요')],
      6:[('information','핵심 정보'),('method','구체적인 확인 사항'),
         ('caution','추가로 알아둘 내용'),('checklist','함께 확인할 내용'),
         ('action','마지막으로 점검하세요')],
    }
    cards=[Card('hook',hook,[topic.title])]
    for (role, heading), items in zip(role_names[opts.count],pages):
        cards.append(Card(role,heading,items))
    if opts.next_topic.strip():
        cards[-1].footnote=f'다음 편 예정: {opts.next_topic.strip()}'
    elif series_note:
        cards[-1].footnote=series_note
    else:
        cards[-1].footnote='저장해 두고 필요할 때 다시 확인하세요'
    return cards,selected


def _wrap_full(draw, text, fontobj, max_width):
    """Text wraps without ellipsis or silent truncation."""
    result=[]
    for paragraph in str(text).split('\n'):
        if not paragraph:result.append('');continue
        current=''
        for word in paragraph.split(' '):
            candidate=(current+' '+word).strip()
            if width(draw,candidate,fontobj)<=max_width:
                current=candidate
            else:
                if current:result.append(current)
                current=''
                for ch in word:
                    if width(draw,current+ch,fontobj)>max_width and current:
                        result.append(current);current=ch
                    else:current+=ch
        if current:result.append(current)
    return result


def _fit_lines(draw, text, max_width, max_height, preferred, smallest, max_lines, bold=True):
    for sz in range(preferred,smallest-1,-1):
        f=font(sz,bold)
        lines=_wrap_full(draw,text,f,max_width)
        step=int(sz*1.37)
        if len(lines)<=max_lines and len(lines)*step<=max_height:
            return lines,f,step
    raise ValueError(f'카드 텍스트가 공간을 초과합니다. 문장을 줄여 주세요: {text[:65]}')


def _write_fit(draw,text,x,y,w,h,preferred,minimum,lines,color,bold=True):
    wrap,f,step=_fit_lines(draw,text,w,h,preferred,minimum,lines,bold)
    for s in wrap:
        draw.text((x,y),s,font=f,fill=color)
        y+=step
    return y


def render_card(card: Card, topic: Topic, opts: CarouselOptions, number: int, destination: Path):
    opts.validate()
    if number<1 or number>opts.count:raise ValueError('카드 번호가 범위를 벗어났습니다.')
    bg=COLORS[opts.theme]
    im=Image.new('RGB',SIZE,bg['bg']); d=ImageDraw.Draw(im)
    ink,accent=bg['ink'],bg['accent']
    d.rounded_rectangle((58,56,1022,1300),radius=28,outline=bg['soft'],width=3)
    d.rounded_rectangle((76,75,1005,92),radius=7,fill=accent)
    d.text((88,122),'LIFEMONEY  |  '+topic.kind,font=font(29,True),fill=ink)
    d.text((865,122),f'{number} / {opts.count}',font=font(29,True),fill=accent)
    if topic.demo:
        d.rounded_rectangle((85,186,480,246),radius=14,fill=accent)
        d.text((103,195),'DEMO · 검증 전 시연용',font=font(25,True),fill='white')
    else:
        d.rounded_rectangle((85,186,475,246),radius=14,fill=accent)
        d.text((103,195),'게시 전 사실 확인 필요',font=font(25,True),fill='white')
    if card.role=='hook':
        # Pilot 13: high-contrast editorial cover (visual attention only).
        # Facts are reserved for subsequent reference pages.
        d.rounded_rectangle((87,278,991,1167),radius=34,fill=ink)
        d.rounded_rectangle((118,306,438,360),radius=21,fill=accent)
        d.text((138,318),'LIFEMONEY · 생활경제',font=font(23,True),fill='white')
        _write_fit(d,card.title,119,390,810,333,84,44,5,'white')
        # Simple, topic-neutral calendar / card / smartphone icon composition.
        # Warm accent provides a visual focal point without implying an unverified fact.
        highlight='#FFD36B'
        d.ellipse((676,738,997,1065),fill=accent)
        d.ellipse((712,780,974,1040),outline=highlight,width=9)
        d.rounded_rectangle((750,762,924,1085),radius=28,fill='#FFFFFF')
        d.rounded_rectangle((770,798,905,1053),radius=16,fill=bg['soft'])
        d.rounded_rectangle((787,822,887,857),radius=10,fill=accent)
        d.line((795,952,818,977,869,911),fill=accent,width=12,joint='curve')
        d.ellipse((730,735,793,798),fill=highlight)
        d.line((750,760,770,780),fill=ink,width=7)
        d.rounded_rectangle((121,795,702,1025),radius=26,fill='#FFFFFF')
        _write_fit(d,'핵심 확인 사항은\n다음 카드에서',151,850,494,137,45,27,3,ink)
        d.rounded_rectangle((118,1094,964,1148),radius=20,fill=highlight)
        d.text((145,1104),'옆으로 넘겨 실용 정보를 확인하세요  →',font=font(27,True),fill=ink)
    elif card.role=='text_info':
        # Two-card utility format: the second card is a substantial, legible text page.
        _write_fit(d,card.title,95,288,870,167,65,38,3,ink)
        pts=card.bullets
        if len(pts)<1 or len(pts)>4:raise ValueError('정보형 텍스트 카드는 1~4개 항목이 적합합니다.')
        d.rounded_rectangle((88,475,991,1147),radius=28,fill='white')
        margin=36
        slot=(600 - 17*(len(pts)-1))//len(pts)
        for j,entry in enumerate(pts):
            y=501+j*(slot+17)
            d.rounded_rectangle((114,y,166,y+53),radius=15,fill=bg['soft'])
            d.text((128,y+6),f'{j+1:02}',font=font(28,True),fill=accent)
            _write_fit(d,entry,188,y+6,757,slot-15,39,25,4,ink,False)
            if j<len(pts)-1:d.line((120,y+slot+2,955,y+slot+2),fill=bg['soft'],width=2)
        if card.footnote:
            _write_fit(d,card.footnote,100,1173,880,71,26,20,2,accent,False)
    else:
        _write_fit(d,card.title,95,285,875,215,70,37,3,ink)
        top=525 if card.role!='single' else 522
        points=card.bullets
        if not 1<=len(points)<=4:
            raise ValueError('정보 카드는 1~4개 항목을 지원합니다. 내용을 삭제하지 말고 분할해 주세요.')
        gap=18; height=(605-(len(points)-1)*gap)//len(points)
        for j,p in enumerate(points):
            y=top+j*(height+gap)
            d.rounded_rectangle((90,y,986,y+height),radius=25,fill='white')
            d.rounded_rectangle((109,y+32,176,y+99),radius=17,fill=bg['soft'])
            d.text((126,y+37),str(j+1),font=font(38,True),fill=accent)
            _write_fit(d,p,209,y+32,744,height-46,43,25,4,ink,False)
        if card.footnote:
            _write_fit(d,card.footnote,102,1174,865,80,26,22,2,accent,False)
    d.line((85,1245,995,1245),fill=bg['soft'],width=3)
    stamp=datetime.now().astimezone().strftime('%Y.%m.%d')
    d.text((93,1260),f'작성일 {stamp} · 게시 전 출처·적용조건 확인',font=font(22),fill=ink)
    destination.parent.mkdir(parents=True,exist_ok=True)
    save_as=destination.with_name(destination.stem+'.tmp'+destination.suffix)
    fmt=opts.image_format.upper()
    if fmt=='JPG': im.save(save_as,'JPEG',quality=93,subsampling=0)
    else:im.save(save_as,'PNG',optimize=True)
    save_as.replace(destination)
    return destination


def filenames(count,ext):
    if count==1: roles=['single']
    elif count==2:roles=['hook','text_information']
    elif count==3:roles=['hook','information','action']
    elif count==4:roles=['hook','information','method','action']
    elif count==5:roles=['hook','information','method','caution','action']
    elif count==6:roles=['hook','information','method','caution','checklist','action']
    else:raise ValueError('카드 수는 1~6장이어야 합니다.')
    return [f'carousel_{i+1:02d}_{role}.{ext.lower()}' for i,role in enumerate(roles)]


def caption_text(topic: Topic, cards: list[Card], status: str, opts: CarouselOptions | None = None):
    """Compose copy from the FINAL visible slides, not stale original topic.points.

    Never claim manual fact approval, latest facts, or an already published episode.
    """
    s=[('※ DEMO: 검증되지 않은 시연용 콘텐츠' if topic.demo else '※ 게시 전 원문 확인 및 검증 필요'),
       '', (cards[0].title if cards else topic.title), '', '카드별 안내']
    for idx,card in enumerate(cards,1):
        s.append(f'{idx}장 · {card.title}')
        if card.role != 'hook':
            s.extend('• '+x for x in card.bullets)
        elif card.bullets:
            s.extend('• '+x for x in card.bullets)
        if card.footnote and card.role!='hook':s.append('안내: '+card.footnote)
        s.append('')
    s+=['본 내용은 시연·검토용입니다. 정책·혜택·수치·적용 조건 및 기준일을 공식 원문에서 직접 확인하세요.',
        '필요할 때 다시 확인할 수 있도록 저장해 두세요.','',
        f'작성일: {datetime.now().astimezone():%Y-%m-%d}',
        '검증 상태: '+status+' (게시 승인 아님)',
        '출처(원문 직접 확인 필요):']
    s.extend(topic.sources or ['미입력 — 게시 전 출처 필수 확인'])
    if opts and opts.series_name.strip():
        s+=['',f'시리즈: {opts.series_name.strip()}']
    if opts and opts.next_topic.strip():
        s+=['다음 편 기획: '+opts.next_topic.strip()+' (발행 예정일 미정)']
    s+=['',card_hashtags(cards).strip()]
    return '\n'.join(s)+'\n'


def save_carousel(topic: Topic, opts: CarouselOptions, root: Path, cards: list[Card] | None=None,
                  existing: Path | None=None, only_index: int | None=None, in_job: bool=False) -> Path:
    """Generate new result set or safely modify exactly one page; never overwrite other jobs."""
    if not existing:
        opts, recommendation = resolve_auto_options(topic,opts)
    else:
        opts.validate()
        recommendation = None
    extra=[x.strip() for x in opts.detail_text.splitlines() if x.strip()] if opts.count in (2,3,4,5,6) else []
    checked_topic=Topic(topic.title,list(topic.points)+extra,list(topic.sources),topic.kind,topic.demo)
    status,warnings=verify_structure(checked_topic)
    reject_confident_duplicates(topic.points[:3], opts.detail_text)
    if status=='BLOCK':raise ValueError('BLOCK: '+'; '.join(warnings))
    if existing:
        out=Path(existing)
        if not (out/'carousel_metadata.json').is_file():raise ValueError('수정할 카드 메타데이터가 없습니다.')
        meta=json.loads((out/'carousel_metadata.json').read_text(encoding='utf-8'))
        if meta['topic']!=asdict(topic) or asdict(CarouselOptions(**meta['options']))!=asdict(opts):
            raise ValueError('기존 결과와 다른 주제/설정입니다. 전체를 새로 제작해 주세요.')
        if only_index is None or only_index<0 or only_index>=opts.count:raise ValueError('유효한 수정 카드 번호가 필요합니다.')
    else:
        root=Path(root);root.mkdir(parents=True,exist_ok=True)
        out=(root/'instagram') if in_job else (root/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8])/'instagram')
        out.mkdir(parents=True,exist_ok=False)
        meta=None
    if cards is None:cards,selected=build_cards(topic,opts)
    else:
        _,selected=choose_hook(topic,opts)
    cards=normalize_slide_cards(cards)
    value_report=report_information_value(cards,topic.points,opts.detail_text,user_edited=bool(existing))
    if not existing and opts.count>1 and value_report['input_omissions']:
        raise ValueError('정보 누락 차단: 원문 입력 정보가 모든 정보 카드에 반영되지 않았습니다.')
    if len(cards)!=opts.count:raise ValueError('카드 수와 내용 개수가 다릅니다.')
    editorial=evaluate_carousel(topic,cards,opts,status)
    if editorial['result']=='BLOCK':
        raise ValueError('콘텐츠 품질 검사 차단: 중복되거나 비어 있는 정보가 있습니다.')
    names=(meta['files'] if existing else filenames(opts.count,'png' if opts.image_format=='PNG' else 'jpg'))
    # Render every target image in a temporary staging directory first.
    # A long paragraph or failed image must not leave a half-made new carousel.
    # For single-page editing, the existing images are preserved on failure.
    with TemporaryDirectory(prefix='.carousel_stage_', dir=str(out.parent)) as tmpdir:
        staged=[]
        for idx in ([only_index] if existing else range(len(cards))):
            staged_file=Path(tmpdir)/names[idx]
            render_card(cards[idx],topic,opts,idx+1,staged_file)
            staged.append((staged_file,out/names[idx]))
        for source,target in staged:
            source.replace(target)
    # A hand-edited card changes published copy; previous source comparison must
    # not remain accidentally discoverable as if it covered the new wording.
    if existing:
        (out/'fact_evidence_report.json').unlink(missing_ok=True)
        (out/'card_fact_evidence_report.json').unlink(missing_ok=True)
    meta={'content_id':out.parent.name,'topic':asdict(topic),'options':asdict(opts),'cards':[asdict(c) for c in cards],
          'hook_selected':selected,'hook_candidates':hook_candidates(topic.title), 'files':names,
          'validation':status,'warnings':warnings, 'publish_ready':False,
          'review_state':'DEMO' if topic.demo else 'REVIEW_REQUIRED',
          'generated_at':(meta or {}).get('generated_at',datetime.now().astimezone().isoformat()),
          'updated_at':datetime.now().astimezone().isoformat(),
          'experiment_group':{1:'A1',2:'B2',3:'C3',4:'D4',5:'D5',6:'D6'}[opts.count],
          'auto_selection':(asdict(recommendation) if recommendation else (meta or {}).get('auto_selection')),
          'format_strategy':('compact_text' if opts.count==2 else 'deep_dive' if opts.count>=4 else 'legacy'),
          'series':{'name':opts.series_name.strip(),'next_topic':opts.next_topic.strip(),'is_scheduled':False},
          'published_at':(meta or {}).get('published_at'),
          'published_url':(meta or {}).get('published_url'),
          'performance':(meta or {}).get('performance',{}),
          'verification':{'automated_fact_check':False,'manual_approval':False,
                          'card_evidence_result':'RECHECK_REQUIRED' if existing else 'NOT_RUN',
                          'requires_reverification':bool(existing)},
          'caption_sync':{'source':'visible_cards','version':'pilot11_v1',
                          'copy_sha256':card_copy_fingerprint(cards),'manual_review_required':True},
          'editorial_preflight':{'result':editorial['result'],'warnings':editorial['counts']['WARN'],
                                 'report':'content_quality_report.json'},
          'information_value':{'result':'REVIEW_REQUIRED', 'report':'information_value_report.json',
                               'retained_all_input_claims':value_report['retained_all_input_claims'],
                               'visual_hook_first':True}}
    value_path=out/'information_value_report.json'
    value_path.with_suffix('.json.tmp').write_text(json.dumps(value_report,ensure_ascii=False,indent=2),encoding='utf-8')
    value_path.with_suffix('.json.tmp').replace(value_path)
    (out/'instagram_caption.txt').write_text(caption_text(topic,cards,status,opts),encoding='utf-8-sig')
    (out/'instagram_hashtags.txt').write_text(card_hashtags(cards),encoding='utf-8-sig')
    (out/'sources.json').write_text(json.dumps({'urls':topic.sources,'verification':'NOT_PERFORMED','created':meta['generated_at']},ensure_ascii=False,indent=2),encoding='utf-8')
    quality_file=out/'content_quality_report.json'
    quality_tmp=out/'content_quality_report.json.tmp'
    quality_tmp.write_text(json.dumps(editorial,ensure_ascii=False,indent=2),encoding='utf-8')
    quality_tmp.replace(quality_file)
    p=out/'carousel_metadata.json';tmp=p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(p)
    return out


def read_carousel(out:Path):
    data=json.loads((Path(out)/'carousel_metadata.json').read_text(encoding='utf-8'))
    return Topic(**data['topic']),CarouselOptions(**data['options']),[Card(**c) for c in data['cards']],data


def check_carousel(out: Path):
    topic,opts,cards,meta=read_carousel(out)
    results=[]
    def add(n,b):results.append({'check':n,'status':'PASS' if b else 'FAIL'})
    add('카드 수',len(cards)==opts.count==len(meta['files']))
    add('안전 검증 상태',meta['validation'] in ('WARN','DEMO') and not meta['publish_ready'])
    add('정보 카드 내용',all(c.title.strip() and (c.role=='hook' or bool(c.bullets)) for c in cards))
    add('필수 파일',all((Path(out)/n).is_file() for n in meta['files']) and
        all((Path(out)/n).is_file() for n in ('instagram_caption.txt','instagram_hashtags.txt','sources.json','carousel_metadata.json')))
    for n in meta['files']:
        with Image.open(Path(out)/n) as im:add(n+' 크기',im.size==SIZE)
    if opts.count>1:add('첫 카드 넘김 유도',cards[0].role=='hook')
    # The quality report is guidance and never a claim of actual fact-checking.
    if meta.get('editorial_preflight'):
        report=Path(out)/'content_quality_report.json'
        add('콘텐츠 중복·정보 점검 보고서',report.is_file())
    if meta.get('information_value'):
        add('정보 충실도 점검 보고서',(Path(out)/'information_value_report.json').is_file())
    # Cannot objectively judge aesthetics, source validity, or clipping from pixels alone.
    results.append({'check':'사실성·스마트폰 시각 검수','status':'WARN'})
    return results
