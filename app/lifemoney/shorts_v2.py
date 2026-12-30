"""핫정보 체크 쇼츠 v2: 장면별 음성 + 장면별 디자인 + 큰 자막 (1080x1920).
장면 종류: hook, list, compare, number, steps, warn, cta"""
from __future__ import annotations
import re, subprocess, shutil, wave, json
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps, ImageFont
from . import graphics as G

W,H=1080,1920
X0,X1=70,930           # 오른쪽 쇼츠 버튼 영역을 피한 내용 폭
NAVY_T=(7,12,30);NAVY_B=(24,38,78)
YEL=(255,214,64);CYAN=(80,225,255);RED=(255,84,92);WHITE=(255,255,255);INK=(14,22,44);GRAY=(168,180,205)
BRAND='핫정보 체크'

def F(size,bold=True):return G.font(size,bold)
def tw(d,t,f):return max((d.textlength(x,font=f) for x in str(t).split('\n')),default=0)

def gradient(top,bot):
    g=Image.linear_gradient('L').resize((W,H))
    return ImageOps.colorize(g,black=top,white=bot).convert('RGB')

def wrap(d,text,f,maxw):
    text=' '.join(str(text).split())   # 줄바꿈·연속 공백을 한 칸으로
    words=text.split(' ');lines=[];cur=''
    for w in words:
        t=(cur+' '+w).strip()
        if tw(d,t,f)<=maxw:cur=t
        else:
            if cur:lines.append(cur)
            if tw(d,w,f)<=maxw:cur=w
            else:
                cur=''
                for ch in w:
                    if tw(d,cur+ch,f)<=maxw:cur+=ch
                    else:lines.append(cur);cur=ch
    if cur:lines.append(cur)
    return lines

def fit_font(d,text,maxw,start,minimum=40):
    s=start
    while s>minimum and tw(d,text,F(s))>maxw:s-=4
    return F(s)

def draw_text_lines(d,lines,f,x,y,fill,step=None,anchor='l',maxw=None):
    step=step or int(f.size*1.22)
    for i,l in enumerate(lines):
        xx=x
        if anchor=='c':xx=x+((maxw or 0)-tw(d,l,f))/2
        d.text((xx,y+i*step),l,font=f,fill=fill)
    return y+len(lines)*step

def pill(d,x,y,text,f,bg,fg,padx=28,pady=12):
    w=tw(d,text,f)+padx*2;h=f.size+pady*2
    d.rounded_rectangle((x,y,x+w,y+h),radius=h//2,fill=bg)
    d.text((x+padx,y+pady-2),text,font=f,fill=fg);return w,h

def check(d,cx,cy,r,bg,fg):
    d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=bg)
    d.line((cx-r*.45,cy+r*.02,cx-r*.1,cy+r*.38,cx+r*.5,cy-r*.35),fill=fg,width=max(6,int(r*.22)),joint='curve')

def arrow_down(d,cx,y,h,color):
    d.line((cx,y,cx,y+h-14),fill=color,width=10)
    d.polygon([(cx-22,y+h-26),(cx+22,y+h-26),(cx,y+h)],fill=color)

def warn_icon(d,cx,cy,r,fg=INK,bg=YEL):
    d.polygon([(cx,cy-r),(cx+r*1.1,cy+r*.85),(cx-r*1.1,cy+r*.85)],fill=bg)
    d.rectangle((cx-6,cy-r*.35,cx+6,cy+r*.3),fill=fg);d.ellipse((cx-7,cy+r*.45,cx+7,cy+r*.6),fill=fg)

def base(kind,progress):
    light=kind in ('hook','cta')
    im=gradient((255,224,92),(255,176,32)) if light else gradient(NAVY_T,NAVY_B)
    d=ImageDraw.Draw(im)
    if not light:
        d.ellipse((520,-260,1260,480),fill=(16,26,58));d.ellipse((-300,1250,520,2050),fill=(14,24,54))
    ink=INK if light else WHITE
    # 진행 막대
    d.rounded_rectangle((X0,150,X1,160),radius=5,fill=(0,0,0) if False else ((200,150,20) if light else (50,62,100)))
    d.rounded_rectangle((X0,150,X0+max(12,(X1-X0)*progress),160),radius=5,fill=INK if light else YEL)
    # 브랜드 표시
    pill(d,X0,182,BRAND,F(36),INK if light else (255,255,255,),YEL if light else INK)
    return im,d,light

def caption(im,d,text,light):
    f=F(60);lines=wrap(d,text,f,X1-X0-60)[:3]
    if not lines:return
    h=len(lines)*76+48;y1=1500;y0=y1-h
    ov=Image.new('RGBA',(W,H),(0,0,0,0));od=ImageDraw.Draw(ov)
    od.rounded_rectangle((X0,y0,X1,y1),radius=36,fill=(8,12,28,225))
    im.paste(Image.alpha_composite(im.convert('RGBA'),ov).convert('RGB'))
    d2=ImageDraw.Draw(im)
    for i,l in enumerate(lines):
        x=X0+30;y=y0+24+i*76
        # 숫자·단위는 노란색으로 강조
        for tok in re.split(r'(\d[\d,\.]*[만천억원%]*\s?[원%]?)',l):
            if not tok:continue
            col=YEL if re.match(r'\d',tok) else WHITE
            d2.text((x,y),tok,font=f,fill=col);x+=tw(d2,tok,f)

def scene_title(d,scene,light,y=300):
    ink=INK if light else YEL
    tag=scene.get('tag')
    if tag:
        pill(d,X0,y,tag,F(44),RED,WHITE);y+=96
    t=scene.get('title','')
    if t:
        f=fit_font(d,t,X1-X0,86,54);lines=wrap(d,t,f,X1-X0)
        y=draw_text_lines(d,lines,f,X0,y,ink)+20
    return y

def draw_hook(d,scene):
    y=330
    if scene.get('tag'):
        pill(d,X0,y,scene['tag'],F(48),RED,WHITE);y+=130
    lines=scene['title'].split('\n')
    cols=[INK,(200,30,40),INK,INK]
    for i,l in enumerate(lines):
        f=fit_font(d,l,X1-X0,170,90)
        d.text((X0,y),l,font=f,fill=cols[i%len(cols)]);y+=int(f.size*1.18)
    if scene.get('sub'):
        y+=30;f=F(54);y=draw_text_lines(d,wrap(d,scene['sub'],f,X1-X0),f,X0,y,INK)

def draw_list(d,scene,vis,light):
    y=scene_title(d,scene,light,300)+10
    items=scene['items'];n=len(items)
    avail=1250-y;h=min(290,(avail-(n-1)*26)//n)
    for i,it in enumerate(items):
        if i>=vis:break
        top=y+i*(h+26)
        d.rounded_rectangle((X0,top,X1,top+h),radius=34,fill=WHITE)
        check(d,X0+70,top+h//2,40,YEL,INK)
        hf=fit_font(d,it['h'],X1-X0-190,66,40)
        dl=[]
        if it.get('d'):
            df=F(42,False);dl=wrap(d,it['d'],df,X1-X0-190)[:2]
        block=int(hf.size*1.2)+len(dl)*50
        ty=top+(h-block)//2
        d.text((X0+144,ty),it['h'],font=hf,fill=INK)
        if dl:draw_text_lines(d,dl,df,X0+144,ty+int(hf.size*1.2),(70,82,112),step=50)

def draw_compare(d,scene,vis,light):
    y=scene_title(d,scene,light,300)+20
    cols=scene['cols'];n=len(cols);gap=24;cw=(X1-X0-gap*(n-1))//n
    rows=max(len(c['rows']) for c in cols);top=y
    for ci,c in enumerate(cols):
        x=X0+ci*(cw+gap)
        if ci>=vis:break
        hh=150+rows*185+10
        d.rounded_rectangle((x,top,x+cw,top+hh),radius=32,fill=WHITE)
        d.rounded_rectangle((x,top,x+cw,top+130),radius=32,fill=YEL if ci==0 else CYAN)
        d.rectangle((x,top+90,x+cw,top+130),fill=YEL if ci==0 else CYAN)
        hf=fit_font(d,c['head'],cw-30,50,30);hl=wrap(d,c['head'],hf,cw-30)[:2]
        draw_text_lines(d,hl,hf,x+18,top+14,INK,step=int(hf.size*1.15))
        for ri,(a,b) in enumerate(c['rows']):
            ry=top+155+ri*185
            d.text((x+22,ry),a,font=F(44,False),fill=(70,82,112))
            bf=fit_font(d,b,cw-44,78,40);d.text((x+22,ry+58),b,font=bf,fill=INK)
            if ri<len(c['rows'])-1:d.line((x+22,ry+162,x+cw-22,ry+162),fill=(220,226,240),width=3)

def draw_number(d,scene,vis,light):
    y=scene_title(d,scene,light,300)+30
    big=scene.get('big') or (scene.get('chips') or [scene.get('title','')])[0];f=fit_font(d,big,X1-X0-40,260 if len(scene.get('chips',[]))<3 else 190,110)
    bh=int(f.size*1.35)+40
    d.rounded_rectangle((X0,y,X1,y+bh),radius=40,fill=WHITE)
    d.text((X0+(X1-X0-tw(d,big,f))/2,y+22),big,font=f,fill=INK)
    y+=bh+40
    if scene.get('sub'):
        sf=F(54);y=draw_text_lines(d,wrap(d,scene['sub'],sf,X1-X0),sf,X0,y,WHITE)+16
    chips=scene.get('chips',[])
    for i,c in enumerate(chips):
        if i>=vis-1:break
        cf=fit_font(d,c,X1-X0-80,54,34)
        d.rounded_rectangle((X0,y,X1,y+104),radius=30,fill=CYAN if i%2==0 else YEL)
        d.text((X0+40,y+(104-cf.size)//2-6),c,font=cf,fill=INK);y+=104+16

def draw_steps(d,scene,vis,light):
    y=scene_title(d,scene,light,300)+20
    steps=scene['steps'];n=len(steps);avail=1250-y;h=min(230,(avail-(n-1)*70)//n)
    for i,s in enumerate(steps):
        if i>=vis:break
        top=y+i*(h+70)
        d.rounded_rectangle((X0,top,X1,top+h),radius=30,fill=WHITE)
        d.ellipse((X0+24,top+h//2-40,X0+104,top+h//2+40),fill=YEL);d.text((X0+52,top+h//2-38),str(i+1),font=F(62),fill=INK)
        hf=fit_font(d,s['h'],X1-X0-230,60,36);dl=s.get('d') or ''
        block=int(hf.size*1.2)+(52 if dl else 0);ty=top+(h-block)//2
        d.text((X0+136,ty),s['h'],font=hf,fill=INK)
        if dl:d.text((X0+136,ty+int(hf.size*1.2)),dl,font=fit_font(d,dl,X1-X0-230,44,30),fill=(70,82,112))
        if i<n-1 and i+1<vis:arrow_down(d,(X0+X1)//2,top+h+6,58,YEL)

def draw_warn(d,scene,vis,light):
    y=330
    d.rounded_rectangle((X0,y,X1,y+640),radius=44,fill=(255,236,190))
    warn_icon(d,(X0+X1)//2,y+150,95)
    f=fit_font(d,scene['title'],X1-X0-80,84,50);ls=wrap(d,scene['title'],f,X1-X0-80)
    draw_text_lines(d,ls,f,X0+40,y+290,INK,anchor='c',maxw=X1-X0-80)
    if scene.get('sub'):
        sf=F(44,False);draw_text_lines(d,wrap(d,scene['sub'],sf,X1-X0-100)[:3],sf,X0+50,y+290+len(ls)*int(f.size*1.22)+20,(90,60,10),anchor='c',maxw=X1-X0-100)

def draw_cta(d,scene):
    y=330
    # 북마크 아이콘
    d.polygon([(X0+30,y),(X0+30+170,y),(X0+30+170,y+230),(X0+30+85,y+170),(X0+30,y+230)],fill=INK)
    y+=290
    for i,l in enumerate(scene['title'].split('\n')):
        f=fit_font(d,l,X1-X0,130,80);d.text((X0,y),l,font=f,fill=INK if i%2==0 else (200,30,40));y+=int(f.size*1.2)
    if scene.get('sub'):
        y+=30;f=F(54);draw_text_lines(d,wrap(d,scene['sub'],f,X1-X0),f,X0,y,INK)

def render_frame(scene,vis,cap,progress,path):
    kind=scene['kind'];im,d,light=base(kind,progress)
    if kind=='hook':draw_hook(d,scene)
    elif kind=='list':draw_list(d,scene,vis,light)
    elif kind=='compare':draw_compare(d,scene,vis,light)
    elif kind=='number':draw_number(d,scene,vis,light)
    elif kind=='steps':draw_steps(d,scene,vis,light)
    elif kind=='warn':draw_warn(d,scene,vis,light)
    elif kind=='cta':draw_cta(d,scene)
    caption(im,d,cap,light)
    im.save(path,quality=93)

def n_reveal(scene):
    k=scene['kind']
    return {'list':len(scene.get('items',[])),'compare':len(scene.get('cols',[])),'steps':len(scene.get('steps',[])),'number':1+len(scene.get('chips',[]))}.get(k,1)

def caption_chunks(speak_text):
    """자막 덩어리: 문장 단위, 길면 쉼표·공백 기준으로 나눕니다(최대 약 28자)."""
    d=ImageDraw.Draw(Image.new('RGB',(10,10)));f=F(60)
    sents=[s.strip() for s in re.split(r'(?<=[.!?])\s+',speak_text.strip()) if s.strip()]
    out=[]
    for s in sents:
        s=s.rstrip('.')
        parts=[p.strip() for p in re.split(r'(?<=,)\s+',s)]
        cur=''
        for p in parts:
            t=(cur+' '+p).strip()
            if len(wrap(d,t,f,X1-X0-60))<=2:cur=t
            else:
                if cur:out.append(cur)
                if len(wrap(d,p,f,X1-X0-60))<=2:cur=p
                else:
                    ws=p.split(' ');c2=''
                    for w in ws:
                        t2=(c2+' '+w).strip()
                        if len(wrap(d,t2,f,X1-X0-60))<=2:c2=t2
                        else:out.append(c2);c2=w
                    cur=c2
        if cur:out.append(cur)
    return out

def wav_dur(p):
    with wave.open(str(p),'rb') as w:return w.getnframes()/w.getframerate()

def build(scenes,audio_files,out_mp4,work,ffmpeg,gap=0.18,silent_cps=5.6,progress=print):
    """scenes: 장면 사전 목록. audio_files: 장면별 wav 목록(없으면 글자 수로 길이 추정)."""
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    durs=[]
    for i,s in enumerate(scenes):
        if audio_files:durs.append(wav_dur(audio_files[i])+gap)
        else:durs.append(max(2.5,len(s['speak'])/silent_cps)+gap)
    total=sum(durs);frames=[];t=0.0;n=0
    for i,s in enumerate(scenes):
        chunks=caption_chunks(s['speak']) or ['']
        weights=[max(1,len(c.replace(' ',''))) for c in chunks];sw=sum(weights);reveal=n_reveal(s)
        for k,c in enumerate(chunks):
            span=durs[i]*weights[k]/sw
            vis=min(reveal,1+int(k*reveal/len(chunks))) if reveal>1 else 1
            if k==len(chunks)-1:vis=reveal
            p=work/f'f_{n:03d}.jpg'
            render_frame(s,vis,c,(t+span/2)/total,p)
            frames.append((p,span));t+=span;n+=1
    lst=work/'frames.ffconcat'
    with lst.open('w',encoding='utf-8') as f:
        for p,sp in frames:f.write(f"file '{p.name}'\nduration {sp:.3f}\n")
        f.write(f"file '{frames[-1][0].name}'\n")
    cmd=[ffmpeg,'-v','error','-y','-f','concat','-safe','0','-i',str(lst)]
    if audio_files:
        joined=work/'voice.wav';joint(audio_files,joined,gap);cmd+=['-i',str(joined)]
    else:cmd+=['-f','lavfi','-i','anullsrc=r=44100:cl=mono']
    cmd+=['-vf','fps=30,format=yuv420p','-c:v','libx264','-preset','veryfast','-crf','20']
    if audio_files:cmd+=['-af','loudnorm=I=-16:TP=-1.5:LRA=7']
    cmd+=['-c:a','aac','-b:a','160k','-shortest',str(out_mp4)]
    r=subprocess.run(cmd,cwd=str(work),capture_output=True)
    if r.returncode:raise RuntimeError('영상 합성 실패: '+r.stderr.decode('utf-8','replace')[-600:])
    return total

def joint(files,dst,gap):
    fmt=None;chunks=[]
    for p in files:
        with wave.open(str(p),'rb') as w:
            m=(w.getnchannels(),w.getsampwidth(),w.getframerate())
            if fmt and m!=fmt:raise RuntimeError('음성 형식이 서로 다릅니다.')
            fmt=m;chunks.append(w.readframes(w.getnframes()))
    with wave.open(str(dst),'wb') as o:
        o.setnchannels(fmt[0]);o.setsampwidth(fmt[1]);o.setframerate(fmt[2])
        sil=b'\x00'*(int(gap*fmt[2])*fmt[0]*fmt[1])
        for c in chunks:o.writeframes(c+sil)
