"""Reusable LifeMoney approved 5-card visual language (PIL, offline).

Inspired by the user's approved editorial mock-up: visual-first cover,
legible numbered information cards, Android/Apple-specific accents, and a
high-contrast resolution card. All text comes from the evidence pack.
No hard-coded subscription claims are drawn.
"""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance
from .carousel import SIZE
from .graphics import font

NAVY='#101D39'


def _label(draw, msg, x, y, width, height, fit, color, start, min_size, bold=True, max_lines=2):
    return fit(draw,msg,x,y,width,height,start,min_size,color,bold,max_lines)


def _header(draw, idx, count, dark=False):
    text='#FFFFFF' if dark else '#17233B'
    draw.text((68,57),'핫정보 체크',font=font(31,True),fill=text)
    draw.text((1010,58),f'{idx:02d}/{count:02d}',font=font(28,True),fill=text,anchor='ra')
    draw.line((68,116,1012,116),fill='#425474' if dark else '#D8E1ED',width=2)


def _cover(pack, slide, art, count, fit, brand):
    if art and Path(art).is_file():
        with Image.open(art) as f: image=f.convert('RGB')
        factor=max(SIZE[0]/image.width,SIZE[1]/image.height)
        image=image.resize((round(image.width*factor),round(image.height*factor)),Image.Resampling.LANCZOS)
        left=(image.width-SIZE[0])//2;top=(image.height-SIZE[1])//2
        image=image.crop((left,top,left+SIZE[0],top+SIZE[1]))
    else:
        image=Image.new('RGB',SIZE,'#142542')
        d=ImageDraw.Draw(image)
        d.ellipse((530,530,1310,1310),outline='#3B82F6',width=27)
        d.rounded_rectangle((608,732,983,1100),radius=28,fill='#29476E',outline='#FFD762',width=6)
        d.rounded_rectangle((645,780,948,868),radius=20,fill='#395FF0')
    fade=Image.new('RGBA',SIZE,(0,0,0,0));g=ImageDraw.Draw(fade)
    for y in range(SIZE[1]):
        alpha=int(208*(1-y/950)+32) if y<720 else int(30+78*(y-720)/(SIZE[1]-720))
        g.line((0,y,SIZE[0],y),fill=(4,14,38,max(0,min(235,alpha))),width=1)
    image=Image.alpha_composite(image.convert('RGBA'),fade).convert('RGB')
    d=ImageDraw.Draw(image)
    d.rounded_rectangle((68,64,403,132),radius=25,fill='#1B355E',outline='#5B83AE',width=2)
    _label(d,brand(pack),94,80,290,43,fit,'#FFFFFF',28,23)
    _label(d,slide['eyebrow'],68,205,940,108,fit,'#FFFFFF',79,51,max_lines=2)
    _label(d,slide['title'],68,335,940,130,fit,'#FFEB68',86,57,max_lines=2)
    if slide['subtitle']:
        _label(d,slide['subtitle'],70,490,920,170,fit,'#FFFFFF',43,29,max_lines=3)
    d.rounded_rectangle((68,1138,1000,1216),radius=23,fill='#F7FAFF')
    _label(d,slide['footer'] or '넘겨서 자세히 확인하세요 →',93,1154,875,56,fit,'#142444',32,23,max_lines=2)
    d.text((1001,1260),f'01 / {count:02d}',font=font(26,True),fill='#FFFFFF',anchor='ra')
    return image


def _info(slide, num, count, sources, fit):
    eyebrow=str(slide['eyebrow'])
    is_apple='아이폰' in eyebrow or 'iPhone' in eyebrow or 'Apple' in eyebrow
    is_help=slide['role'] in ('help','caution')
    accent='#7650C0' if is_apple else ('#F5D66E' if is_help else '#2563EB')
    dark=is_help
    bg='#101D39' if dark else ('#F7F5FE' if is_apple else '#F5F8FE')
    image=Image.new('RGB',SIZE,bg)
    d=ImageDraw.Draw(image)
    _header(d,num,count,dark)
    eyebrow_width=min(540,max(235, 70+len(eyebrow)*26))
    d.rounded_rectangle((68,160,68+eyebrow_width,213),radius=18,fill='#344466' if dark else ('#EAE4FF' if is_apple else '#E6EAFE'))
    _label(d,eyebrow,94,170,eyebrow_width-36,37,fit,'#F4E6BA' if dark else ('#5B3AAA' if is_apple else '#2848AE'),28,21)
    _label(d,slide['title'],68,242,930,164,fit,'#FFFFFF' if dark else ('#6743B5' if is_apple else '#17233B'),65,42,max_lines=2)
    if slide['subtitle']:
        _label(d,slide['subtitle'],70,411,930,57,fit,'#F8E57E' if dark else ('#68568D' if is_apple else '#2457C8'),40,24,max_lines=1)
    entries=slide['items'];n=len(entries)
    gap=15;top=478;bottom=1110
    height=min(178,(bottom-top-(n-1)*gap)//n)
    if height<128:raise ValueError('정보 카드의 항목이 너무 많습니다. 카드 수를 늘려 주세요.')
    for i,entry in enumerate(entries):
        y=top+i*(height+gap)
        d.rounded_rectangle((68,y,1012,y+height),radius=24,fill='#1D2D4E' if dark else '#FFFFFF',outline='#3C4C70' if dark else ('#E3DAF5' if is_apple else '#D8E3F7'),width=2)
        d.rounded_rectangle((92,y+24,157,y+88),radius=18,fill=accent)
        number_color='#17233B' if dark else '#FFFFFF'
        d.text((124,y+56),f'{i+1:02}',font=font(26,True),fill=number_color,anchor='mm')
        _label(d,entry['heading'],180,y+17,806,61,fit,'#FFFFFF' if dark else '#16223C',37,25,max_lines=2)
        _label(d,entry['detail'],182,y+80,799,height-85,fit,'#D6E0EF' if dark else '#52617A',26,20,bold=False,max_lines=2)
    if slide['footer']:
        d.rounded_rectangle((68,1125,1012,1211),radius=21,fill='#F6E9BC' if dark else ('#EAE4F9' if is_apple else '#E1ECFF'))
        _label(d,slide['footer'],91,1139,900,62,fit,'#493813' if dark else ('#56389B' if is_apple else '#1744A0'),27,20,max_lines=2)
    src_names=' · '.join(sources[sid]['name'] for sid in sources if any(sid in x['sources'] for x in entries))
    d.line((68,1231,1012,1231),fill='#45536D' if dark else '#D7DEE9',width=2)
    _label(d,'출처 '+src_names,68,1250,946,47,fit,'#B8C5DB' if dark else '#65748B',22,17,bold=False,max_lines=2)
    return image


def render_premium_card(pack, slide, index, count, sources, art, fit, brand):
    if index==1:return _cover(pack,slide,art,count,fit,brand)
    return _info(slide,index,count,sources,fit)
