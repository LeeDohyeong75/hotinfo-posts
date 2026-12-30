from __future__ import annotations
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import os, textwrap

PALETTES = {
    '생활경제': ((13,24,47), (41,115,188), (128,236,214)),
    '생활정보': ((26,38,47), (39,116,119), (245,212,121)),
    '정책안내': ((32,27,66), (92,65,154), (191,165,255)),
}


def locate_font(bold=False) -> str:
    if os.name == 'nt':
        root = Path(os.environ.get('WINDIR','C:/Windows')) / 'Fonts'
        options = ['malgunbd.ttf', 'malgun.ttf'] if bold else ['malgun.ttf','malgunbd.ttf']
    else:
        root = Path('/usr/share/fonts/truetype/nanum')
        options = ['NanumBarunGothicBold.ttf','NanumGothicBold.ttf'] if bold else ['NanumBarunGothic.ttf','NanumGothic.ttf']
    for name in options:
        p = root/name
        if p.is_file():
            return str(p)
    raise FileNotFoundError('한글 글꼴을 찾을 수 없습니다. Windows 맑은 고딕 또는 나눔 고딕이 필요합니다.')


def font(size: int, bold=False):
    return ImageFont.truetype(locate_font(bold), size)


def width(d, s, f):
    return d.textbbox((0,0), s, font=f)[2]


def wrap_lines(d, text, f, maxw, max_lines=5):
    tokens = text.split()
    if not tokens:
        return ['']
    result, acc = [], ''
    for token in tokens:
        cand = token if not acc else acc+' '+token
        if width(d,cand,f) <= maxw:
            acc = cand
            continue
        if acc:
            result.append(acc)
        acc = token
        # Handle one long unbroken word.
        if width(d,acc,f)>maxw:
            acc = ''
            for ch in token:
                if width(d,acc+ch,f) > maxw and acc:
                    result.append(acc); acc = ch
                else:
                    acc+=ch
    if acc: result.append(acc)
    if len(result)>max_lines:
        result=result[:max_lines]
        while result[-1] and width(d,result[-1]+'…',f)>maxw:
            result[-1]=result[-1][:-1]
        result[-1] += '…'
    return result


def txt(d, text, x, y, f, fill, maxw, spacing, max_lines=6):
    lines=wrap_lines(d,text,f,maxw,max_lines)
    for line in lines:
        d.text((x,y),line,font=f,fill=fill,stroke_width=0)
        y += spacing
    return y


def canvas(w,h,kind):
    dark, blue, accent=PALETTES.get(kind,PALETTES['생활경제'])
    im=Image.new('RGB',(w,h)); d=ImageDraw.Draw(im)
    for y in range(h):
        t=y/h
        col=tuple(int(dark[i]*(1-t*.47)+blue[i]*(t*.47)) for i in range(3))
        d.line((0,y,w,y),fill=col)
    d.ellipse((w*.59,-h*.1,w*1.33,h*.36),fill=tuple(min(255,x+12) for x in blue),width=1)
    d.ellipse((-w*.65,h*.69,w*.3,h*1.38),outline=(*accent,),width=max(5,w//130))
    return im,d,accent


def fitted(d,text,box,size,bold=True,fill='white',max_lines=3,min_size=24):
    x,y,w,h=box
    for n in range(size,min_size-1,-1):
        f=font(n,bold);lines=wrap_lines(d,text,f,w,10000);step=int(n*1.32)
        if len(lines)<=max_lines and len(lines)*step<=h:
            for i,line in enumerate(lines):d.text((x,y+i*step),line,font=f,fill=fill)
            return
    raise ValueError('텍스트 영역 초과: 내용을 줄여 주세요 — '+text[:50])




def render_scene(plan,scene,idx,path:Path,size=(1080,1920)):
    if getattr(plan,'mode','legacy')=='quick':
        from .shorts_graphics import render_quick
        return render_quick(plan,scene,idx,path,size)
    im,d,accent=canvas(1080,1920,plan.topic.kind)
    d.text((80,180),'LifeMoney  /  '+scene.label,font=font(34,True),fill=accent)
    # All essential content stays left of the Shorts action rail (x=900).
    d.rounded_rectangle((65,440,900,1080),radius=30,fill=(245,250,252))
    fitted(d,scene.headline,(100,540,750,420),78,fill=(24,48,72),max_lines=4,min_size=38)
    for i in range(len(plan.scenes)):
        x=80+i*min(150,800/len(plan.scenes))
        d.rounded_rectangle((x,1160,x+90,1170),radius=5,fill=accent if i<=idx else (80,100,120))
    if plan.topic.demo:d.text((80,280),'DEMO · 사실 검증되지 않은 시연용',font=font(30,True),fill=(255,223,159))
    if size!=(1080,1920):im=im.resize(size,Image.Resampling.LANCZOS)
    path.parent.mkdir(parents=True,exist_ok=True);im.save(path,quality=95);return path


# Keep the v0.1.0 public rendering entry point.
def render_instagram(plan,path):
    from .templates import render_instagram as render
    return render(plan,path)
