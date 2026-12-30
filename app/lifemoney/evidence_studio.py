"""Pilot 17: multi-source, source-linked evidence pack -> review-only carousel.

No browsing, AI claims, voice API, upload or publication. A human-curated evidence pack
must contain every sentence and the official source IDs it rests on. Rendering does
not expand the claims. A cover illustration is cosmetic and never evidence.
"""
from __future__ import annotations
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import json
import re
import uuid
import shutil

from PIL import Image, ImageDraw, ImageEnhance

from .carousel import SIZE, Card, CarouselOptions, read_carousel
from .card_sync import card_copy_fingerprint, card_hashtags
from .core import Topic
from .graphics import font

ALLOWED_ROLE = {'cover', 'checklist', 'method', 'caution', 'help', 'action'}
NAVY = '#111B38'
NAVY2 = '#172748'
TEAL = '#0C877D'
CORAL = '#F16A5B'
GOLD = '#F4C65C'


def _wrap(draw, msg: str, f, max_width: int) -> list[str]:
    lines=[]
    for paragraph in msg.split('\n'):
        segment=''
        for ch in paragraph:
            cand=segment+ch
            if draw.textbbox((0,0),cand,font=f)[2]<=max_width:
                segment=cand
            else:
                if segment:lines.append(segment)
                segment=ch
        lines.append(segment)
    return lines


def _fit(draw,msg,x,y,max_width,max_height,start,min_size,color,bold=True,max_lines=5):
    msg=str(msg).strip()
    if not msg: return 0
    for sz in range(start,min_size-1,-1):
        face=font(sz,bold)
        lines=_wrap(draw,msg,face,max_width)
        step=int(sz*1.38)
        if len(lines)<=max_lines and len(lines)*step <= max_height:
            for i,line in enumerate(lines):
                draw.text((x,y+i*step),line,font=face,fill=color)
            return len(lines)*step
    raise ValueError('화면 공간 초과: 문구를 줄이거나 카드 수를 늘려 주세요: '+msg[:60])


def _record_sources(raw):
    if not isinstance(raw,list) or not raw:raise ValueError('자료팩에 공식 출처가 필요합니다.')
    sources={}
    for s in raw:
        name=s.get('name','').strip();url=s.get('url','').strip();sid=s.get('id','').strip()
        if not re.match(r'^https://[^\s/]+/\S*$',url) or not sid or not name or sid in sources:
            raise ValueError('출처 ID·기관명·HTTPS URL을 확인해 주세요.')
        sources[sid]={'id':sid,'name':name,'url':url,'checked_at':s.get('checked_at','')}
    return sources


def validate_pack(pack):
    """Validate structural completeness; no implicit factual validation."""
    if not isinstance(pack,dict):raise ValueError('JSON 최상단은 객체여야 합니다.')
    if not str(pack.get('topic','')).strip():raise ValueError('주제가 비어 있습니다.')
    sources=_record_sources(pack.get('sources'))
    if pack.get('visual_style','default') not in ('default','approved_editorial'):
        raise ValueError('디자인 종류는 default 또는 approved_editorial을 선택하세요.')
    slides=pack.get('cards')
    if not isinstance(slides,list) or len(slides)<2 or len(slides)>6:
        raise ValueError('표지 포함 2~6장의 카드가 필요합니다.')
    if slides[0].get('role')!='cover':raise ValueError('첫 번째 카드는 반드시 표지여야 합니다.')
    normalized=[]
    source_claims=[]
    for i,card in enumerate(slides):
        role=card.get('role'); title=str(card.get('title','')).strip()
        if role not in ALLOWED_ROLE or not title or len(title)>90:
            raise ValueError(f'{i+1}장 역할·제목을 확인해 주세요.')
        if i and role=='cover':raise ValueError('표지 카드는 첫 장에만 사용할 수 있습니다.')
        raw_items=card.get('items',[])
        if i and (not isinstance(raw_items,list) or not 1<=len(raw_items)<=4):
            raise ValueError(f'{i+1}장 항목은 1~4개로 작성하세요.')
        if i==0 and raw_items:raise ValueError('표지에는 정보 항목을 넣지 마세요.')
        items=[]
        for j,item in enumerate(raw_items):
            head=str(item.get('heading','')).strip();body=str(item.get('detail','')).strip()
            refs=item.get('sources',[])
            if (not head or not body or len(head)>52 or len(body)>140 or
                not isinstance(refs,list) or not refs or any(ref not in sources for ref in refs)):
                raise ValueError(f'{i+1}장 {j+1}번 항목: 제목·본문·출처를 확인하세요.')
            kind=item.get('kind','source_based')
            if kind not in {'source_based','practical_checklist','general_tip'}:
                raise ValueError(f'{i+1}장 {j+1}번 항목의 근거 유형을 확인하세요.')
            items.append({'heading':head,'detail':body,'sources':refs,'kind':kind})
            source_claims.append({'card':i+1,'heading':head,'detail':body,'source_ids':refs,
                                  'source_urls':[sources[ref]['url'] for ref in refs],
                                  'verification':'MANUAL_RECHECK_REQUIRED',
                                  'evidence_type': ('GENERAL_ADVICE_NOT_DIRECT_QUOTE' if item.get('kind')=='general_tip' else 'SOURCE_GROUNDED_REPHRASE')})
        footer=str(card.get('footer','')).strip()
        footer_refs=card.get('footer_sources',[])
        if not isinstance(footer_refs,list) or any(sid not in sources for sid in footer_refs):
            raise ValueError(f'{i+1}장 하단 안내의 출처 ID가 잘못됐습니다.')
        if len(footer)>160:
            raise ValueError(f'{i+1}장 하단 안내의 길이 또는 출처를 확인하세요.')
        normalized.append({'role':role,'title':title,'eyebrow':str(card.get('eyebrow','')).strip(),
                           'subtitle':str(card.get('subtitle','')).strip(),
                           'footer':footer, 'footer_sources':footer_refs, 'items':items})
    if len(source_claims)<3:raise ValueError('저장 가치 평가를 위해 최소 3개 이상의 실용 항목을 작성하세요.')
    return normalized,sources,source_claims


def _brand_label(pack):
    # Generic packs must never inherit another series episode number.
    label=str(pack.get('id','')).strip().upper().replace('-', ' ')
    return '핫정보 체크'


def _draw_cover(card, pack, image_path, count):
    if image_path and Path(image_path).is_file():
        with Image.open(image_path) as source:
            art=source.convert('RGB')
        # Cover/resize; a third-party photo is NOT requested or downloaded.
        scale=max(SIZE[0]/art.width,SIZE[1]/art.height)
        art=art.resize((round(art.width*scale),round(art.height*scale)),Image.Resampling.LANCZOS)
        left=(art.width-SIZE[0])//2;top=(art.height-SIZE[1])//2
        im=art.crop((left,top,left+SIZE[0],top+SIZE[1]))
        im=ImageEnhance.Brightness(im).enhance(.85)
    else:
        im=Image.new('RGB',SIZE,NAVY)
        gd=ImageDraw.Draw(im)
        gd.ellipse((554,660,1195,1301),outline='#1D807F',width=25)
        gd.ellipse((622,727,1127,1233),outline='#4A6587',width=7)
        gd.rounded_rectangle((619,815,976,1131),radius=36,fill=NAVY2,outline=GOLD,width=5)
        gd.rounded_rectangle((654,854,937,930),radius=18,fill=TEAL)
        gd.ellipse((834,1014,915,1095),fill=CORAL)
    # Readable gradient from top to mid, while preserving illustration at bottom.
    gradient=Image.new('RGBA',SIZE,(0,0,0,0)); gd=ImageDraw.Draw(gradient)
    for y in range(780):
        alpha=int(240*(1-y/1000))
        gd.line((0,y,1080,y),fill=(10,17,36,max(30,alpha)),width=1)
    im=Image.alpha_composite(im.convert('RGBA'),gradient).convert('RGB')
    draw=ImageDraw.Draw(im)
    draw.rounded_rectangle((62,65,370,126),radius=26,fill=TEAL)
    _fit(draw,_brand_label(pack),91,80,300,43,28,23,'#FFFFFF')
    _fit(draw,card['eyebrow'] or '무료 체험·정기결제 점검',74,183,900,62,37,31,GOLD)
    _fit(draw,card['title'],68,274,935,390,88,56,'#FFFFFF',max_lines=4)
    if card['subtitle']:
        draw.rounded_rectangle((68,661,985,780),radius=18,fill='#152E50')
        _fit(draw,card['subtitle'],92,684,862,85,42,28,'#FFFFFF',max_lines=2)
    draw.rounded_rectangle((71,1173,1003,1245),radius=18,fill=GOLD)
    _fit(draw,card.get('footer') or '옆으로 넘겨서 확인하세요 →',104,1191,870,54,35,25,NAVY,max_lines=2)
    _fit(draw,f'1 / {count}',898,87,120,42,29,23,'#FFFFFF')
    return im


def _draw_info(card, pack, n, count, sources):
    im=Image.new('RGB',SIZE,'#EDF3F7');draw=ImageDraw.Draw(im)
    draw.rectangle((0,0,1080,213),fill=NAVY)
    role_color=CORAL if card['role'] in ('caution','help') else TEAL
    draw.rounded_rectangle((65,52,460,105),radius=16,fill=role_color)
    _fit(draw,card['eyebrow'] or '실천 가이드',84,62,354,43,27,22,'#FFFFFF')
    _fit(draw,f'{n} / {count}',887,63,118,45,29,22,'#FFFFFF')
    _fit(draw,card['title'],66,245,943,156,64,39,NAVY,max_lines=3)
    if card['subtitle']:
        _fit(draw,card['subtitle'],71,411,944,76,32,24,'#466077',bold=False,max_lines=2)
    entries=card['items']; start=510 if card['subtitle'] else 454
    last=1130
    step=(last-start-18*(len(entries)-1))//len(entries)
    if step<137:raise ValueError('카드 내용이 너무 많습니다. 카드를 추가하세요.')
    for i,item in enumerate(entries):
        y=start+i*(step+18)
        draw.rounded_rectangle((66,y,1012,y+step),radius=19,fill='#FFFFFF')
        draw.rounded_rectangle((86,y+21,151,y+86),radius=14,fill='#DCEFEB' if role_color==TEAL else '#FBE4DF')
        _fit(draw,str(i+1).zfill(2),100,y+33,43,38,29,23,role_color)
        # Each item must fit in available space; never crop or use ellipsis.
        top_h=_fit(draw,item['heading'],183,y+20,791,min(66,step//3),40,27,NAVY,max_lines=2)
        remaining=step-(top_h+35)
        _fit(draw,item['detail'],185,y+26+top_h,784,max(43,remaining),34,22,'#34485D',False,max_lines=4)
    draw.rectangle((0,1165,1080,1350),fill=NAVY2)
    used={s for item in entries for s in item['sources']}
    source_names=' · '.join(sources[s]['name'] for s in sources if s in used)
    _fit(draw,'출처  '+source_names,78,1188,925,47,26,20,'#E8EDF5',max_lines=2)
    label=card['footer'] or '메뉴·적용조건은 게시 전에 다시 확인해 주세요.'
    _fit(draw,label,78,1244,925,58,26,21,'#F4C65C',max_lines=2)
    return im


def save_evidence_carousel(pack:dict,root:Path,art:Path|None=None) -> Path:
    """Clean up failed new jobs. Existing output jobs are never modified."""
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    before={p for p in root.glob('.pilot17_stage_*')}
    try:
        return _save_evidence_carousel(pack,root,art)
    finally:
        for partial in set(root.glob('.pilot17_stage_*'))-before:
            shutil.rmtree(partial,ignore_errors=True)


def _save_evidence_carousel(pack:dict,root:Path,art:Path|None=None) -> Path:
    """Create a new job compatible with app's normal carousel viewer.

    Source mapping is recorded per fact. Not an automatic internet verification.
    """
    cards,sources,claims=validate_pack(pack)
    now=datetime.now().astimezone().isoformat(); stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    jobname=stamp+'_'+uuid.uuid4().hex[:8]
    stage=root/('.pilot17_stage_'+uuid.uuid4().hex)
    final=root/jobname
    out=stage/'instagram'
    out.mkdir(parents=True,exist_ok=False)
    all_urls=[s['url'] for s in sources.values()]
    topic=Topic(pack['topic'],[f"{x['heading']}: {x['detail']}" for x in claims[:3]],all_urls,'생활경제',False)
    opts=CarouselOptions(count=len(cards),selection_mode='manual',hook_mode='custom',
                         custom_hook=cards[0]['title'],theme='생활정보형',image_format='PNG')
    # Use standard metadata & captions so normal card navigation and editing work.
    plain_cards=[]
    files=[]
    for i,slide in enumerate(cards,1):
        bullets=[f"{x['heading']}: {x['detail']}" for x in slide['items']]
        item=Card('hook' if i==1 else ('action' if slide['role']=='help' else slide['role']),
                  slide['title'],bullets,slide['footer'])
        plain_cards.append(item)
        filename=f'carousel_{i:02d}_{slide["role"]}.png'
        files.append(filename)
        if pack.get('visual_style')=='approved_editorial':
            from .premium_cards import render_premium_card
            image=render_premium_card(pack,slide,i,len(cards),sources,art,_fit,_brand_label)
        else:
            image=_draw_cover(slide,pack,art,len(cards)) if i==1 else _draw_info(slide,pack,i,len(cards),sources)
        image.save(out/filename,format='PNG',optimize=True)
    footer_map=[{'card':i+1,'text':slide['footer'],'source_ids':slide['footer_sources'],
                 'source_urls':[sources[sid]['url'] for sid in slide['footer_sources']],
                 'evidence_type':('MIXED_GUIDANCE_NOT_DIRECT_QUOTE' if slide['footer_sources'] else 'SOURCE_UNSPECIFIED_NOT_VERIFIED'),
                 'verification':'MANUAL_RECHECK_REQUIRED'}
                for i,slide in enumerate(cards) if slide['footer']]
    source_map={'source_level':'card_and_item','status':'REVIEW_REQUIRED','sources':list(sources.values()),
                'claims':claims,'footer_guidance':footer_map,
                'content_basis':'USER_CURATED_OR_BUNDLED_PACK','auto_fact_checked':False}
    if 'research_provenance' in pack:
        source_map['research_provenance']=pack['research_provenance']
        source_map['content_basis']='USER_REVIEWED_ONLINE_EXCERPTS_NOT_FACT_VERIFIED'
    # Preserve exact source data in every job so approved copy can be revised and reimported.
    (out/'source_pack_snapshot.json').write_text(json.dumps(pack,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (out/'evidence_map.json').write_text(json.dumps(source_map,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'sources.json').write_text(json.dumps({'urls':all_urls,'verification':'NOT_PERFORMED',
                    'source_map':'evidence_map.json','created':now},ensure_ascii=False,indent=2),encoding='utf-8')
    caption=['[LifeMoney · 생활경제]',cards[0]['eyebrow']+' '+cards[0]['title'], cards[0]['subtitle'], '', '저장해 두고 필요할 때 확인하세요.', '']
    for i,slide in enumerate(cards[1:],2):
        caption+=[f'{i}장. {slide["title"]}']
        caption += [f'• {x["heading"]}: {x["detail"]}' for x in slide['items']]
        if slide['footer']:
            caption += ['※ '+slide['footer'].replace('\n',' / ')]
        caption+=['']
    caption+=['※ 적용 경로와 환불 조건은 이용 서비스·버전에 따라 다를 수 있습니다.',
              '※ 일부 실천 팁은 공식 원문 직접 인용이 아닌 일반적 점검 제안입니다.',
              '※ 카드의 근거는 자료팩 기준이며 제작 시 웹 원문 자동 재검증은 하지 않았습니다.',
              f'작성일: {datetime.now().astimezone():%Y-%m-%d}',
              '상태: REVIEW_REQUIRED / 게시 전 최종 검토 필요','','자료:']
    caption += [f'{s["name"]}: {s["url"]}' for s in sources.values()]
    hashtags=card_hashtags(plain_cards)
    caption+=['', hashtags.strip()]
    (out/'instagram_caption.txt').write_text('\n'.join(caption)+'\n',encoding='utf-8-sig')
    (out/'instagram_hashtags.txt').write_text(hashtags,encoding='utf-8-sig')
    meta={'content_id':out.parent.name,'topic':asdict(topic),'options':asdict(opts),'cards':[asdict(c) for c in plain_cards],
          'files':files,'validation':'WARN','publish_ready':False,'review_state':'REVIEW_REQUIRED',
          'generated_at':now,'updated_at':now,'verification':{'automated_fact_check':False,'manual_approval':False,
                    'card_evidence_result':'RECHECK_REQUIRED','requires_reverification':True},
          'caption_sync':{'source':'visible_cards','copy_sha256':card_copy_fingerprint(plain_cards),
                          'version':'pilot18_approved_pack_v1','manual_review_required':True},
          'visual_style':pack.get('visual_style','default'),
          'evidence_pack':{'version':'pilot18','map':'evidence_map.json','snapshot':'source_pack_snapshot.json','sources':len(sources),
                           'claims':len(claims),'review_required':True}}
    value={'status':'REVIEW_REQUIRED', 'input_claims':len(claims), 'displayed_claims':len(claims),
           'retained_all_input_claims':True,'practical_signals':{'action_or_check':len(claims)},
           'warnings':['자료팩에 등록한 문장의 진위 및 최신 상태는 별도로 재검증해야 합니다.'],
           'visual_hook_first':True}
    (out/'information_value_report.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    meta['information_value']={'result':'REVIEW_REQUIRED','report':'information_value_report.json',
                               'retained_all_input_claims':True, 'visual_hook_first':True}
    (out/'carousel_metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(read_carousel(out)[2])==len(cards)
    stage.replace(final)
    return final/'instagram'
