"""Local editorial illustrations. No networking, audio, or timing changes."""
from PIL import Image, ImageDraw
from .graphics import font, fitted
from .subscription_visuals import resolve_scene, draw_scene

def render_quick(plan, scene, idx, path, size):
    light = idx in (2, 4, 7)
    bg = '#EFF3F1' if light else '#101F30'
    ink = '#14283A' if light else '#F5F7F2'
    accent = '#007A70' if light else '#9DE6C5'
    muted = '#506575' if light else '#A5BAC8'
    im = Image.new('RGB', (1080,1920), bg); d=ImageDraw.Draw(im)
    d.text((80,155),'핫정보 체크',font=font(36,True),fill=ink)
    d.text((735,155),f'{idx+1:02} / {len(plan.scenes):02}',font=font(32),fill=muted)
    d.line((80,220,875,220),fill=muted,width=2)
    content_scene = resolve_scene(plan, scene)
    headline = content_scene['headline'] if content_scene else scene.headline
    fitted(d,headline,(80,355,790,300),90,fill=ink,max_lines=3,min_size=44)
    text=scene.narration
    def label(s,box,color=ink,n=48): fitted(d,s,box,n,fill=color,max_lines=3,min_size=32)
    def panel(box,fill): d.rounded_rectangle(box,radius=25,fill=fill)
    paper='#FFFFFF'; dark='#14283A'
    if content_scene:
        draw_scene(d, content_scene, ink, accent)
    elif idx==0 and any(k in plan.topic.title+text for k in ('고정비','결제','구독')):
        # A recognisable payment slip, with a question rather than an invented amount.
        panel((160,690,795,1195),paper)
        label('매달 반복되는 결제',(205,735,530,80),dark,42)
        for j,s in enumerate(['통신비','구독 서비스']):
            y=855+j*125;d.line((205,y+75,735,y+75),fill='#D9E3E5',width=3)
            label(s,(205,y,380,60),dark,38)
            d.arc((660,y,710,y+50),30,330,fill='#007A70',width=5)
        d.ellipse((685,1050,865,1230),fill='#9DE6C5');d.text((735,1065),'?',font=font(115,True),fill=dark)
    elif '무료' in text or '전환일' in text:
        for x,s,col in [(95,'무료 체험','#DDE7EA'),(510,'유료 전환','#9DE6C5')]:
            panel((x,800,x+355,1080),col);label(s,(x+30,865,290,100),dark,48)
        d.line((440,940,500,940),fill=accent,width=9)
        label('전환일 미리 확인',(130,1140,700,70),accent,40)
    elif '할인' in text or '약정' in text:
        for j,s in enumerate(['할인 종료일','약정 조건']):
            x=80+j*410;panel((x,760,x+380,1145),paper)
            d.text((x+35,800),f'0{j+1}',font=font(80,True),fill='#007A70')
            label(s,(x+35,940,310,140),dark,48)
    elif idx == 2 and (('통신비' in text and '구독료' in text) or '반복되는' in text):
        # Avoid three consecutive list cards: visually combine, then summarize.
        for x, label_text in ((105,'통신비'),(525,'구독료')):
            panel((x,760,x+325,1005),paper)
            d.ellipse((x+28,795,x+92,859),fill='#D5F5E8')
            d.ellipse((x+48,815,x+72,839),fill='#007A70')
            label(label_text,(x+28,895,275,86),dark,49)
        d.line((430,880,515,880),fill=accent,width=9)
        label('＋',(440,810,80,76),accent,58)
        panel((155,1090,805,1235),'#9DE6C5')
        label('반복 지출 목록으로 정리',(195,1125,585,100),dark,40)
    elif '결제일' in text or scene.visual=='calendar':
        panel((125,735,835,1160),paper);panel((125,735,835,840),'#007A70')
        label('일정 확인',(170,758,600,65),'white',42)
        for j in range(15):
            x=205+(j%5)*130;y=900+(j//5)*90
            d.ellipse((x-12,y-12,x+12,y+12),fill='#A9BFC5')
        d.ellipse((425,950,505,1030),outline='#007A70',width=8)
        label('결제일 · 환불 조건',(135,1180,720,65),accent,39)
    elif False:
        for j,s in enumerate(['목록 저장','다음 달 재점검']):
            y=760+j*215;panel((90,y,860,y+160),'#9DE6C5' if j==0 else paper)
            d.line((130,y+80,155,y+105,200,y+55),fill='#007A70',width=10)
            label(s,(240,y+45,570,100),dark,49)
    elif '한 가지만' in text:
        d.text((110,680),'1',font=font(350,True),fill=accent)
        label('오늘은\n하나만 점검',(420,830,430,270),ink,66)
    elif '쓰지' in text or scene.visual in ('search','phone'):
        panel((230,700,720,1210),paper);panel((380,720,570,742),dark)
        label('최근 이용 기록',(270,790,400,90),dark,42)
        for j in range(3):
            y=925+j*80;d.line((280,y,535,y),fill='#B4C7CE',width=13)
        d.ellipse((545,970,795,1220),outline=accent,width=17)
        d.line((760,1185,860,1280),fill=accent,width=20)
    else:
        labels=['결제 내역 열기','자동 결제 찾기'] if '자동' in text else ['통신비','구독료','반복 지출'] if '통신비' in text else [scene.label,scene.headline]
        for j,s in enumerate(labels):
            y=720+j*175;panel((80,y,875,y+140),paper)
            d.text((115,y+35),f'{j+1:02}',font=font(48,True),fill='#007A70')
            label(s,(235,y+35,590,90),dark,43)
    # Fixed caption well: graphics end above y=1280; subtitles occupy y=1340..1600.
    panel((55,1340,915,1600),'#091826')
    segment=790/len(plan.scenes)
    for j in range(len(plan.scenes)):
        x=80+j*segment;panel((x,1645,x+segment-12,1653),accent if j<=idx else muted)
    if size!=(1080,1920): im=im.resize(size,Image.Resampling.LANCZOS)
    path.parent.mkdir(parents=True,exist_ok=True);im.save(path,quality=95);return path

def emphasize_ass(path):
    """Color one complete Korean keyword; no timestamps or caption text edits."""
    lines=path.read_text(encoding='utf-8-sig').splitlines()
    for i,line in enumerate(lines):
        if not line.startswith('Dialogue:'):continue
        fields=line.split(',',9)
        for word in ('자동','결제일','환불','전환일','할인','약정','한 가지','저장','고정비','구독료'):
            if word in fields[-1]:
                fields[-1]=fields[-1].replace(word,r'{\c&H00C5E69D&}'+word+r'{\c&H00FFFFFF&}',1);break
        lines[i]=','.join(fields)
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8-sig')
