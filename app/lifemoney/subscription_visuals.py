"""Content-specific pictures for the existing approved LifeMoney 001 script.

Only exact title, narration and source matches use these pictures. The approved
pack supplies every procedure label. No networking, TTS, timing or card edits.
"""
from pathlib import Path
import json
from .graphics import fitted, font

PACK = Path(__file__).resolve().parents[1] / 'quality_examples/lifemoney_001_subscription.json'


def resolve_scene(plan, scene):
    """Fail back to the existing renderer when the user changes the source copy."""
    try:
        pack = json.loads(PACK.read_text(encoding='utf-8'))
        if pack.get('id') != 'LIFEMONEY-001' or plan.topic.title != pack['topic']:
            return None
        if set(plan.topic.sources) != {s['url'] for s in pack['sources']}:
            return None
        c = pack['cards']
        if len(c) != 5 or any(len(card['items']) != 4 for card in c[1:]):
            return None
        recipes = [
            (c[0]['title'], c[0]['eyebrow'].strip()+' '+c[0]['title'].strip(), 'hook', None),
            (c[1]['items'][0]['heading'], c[1]['items'][0]['detail'], 'calendar', None),
            (c[1]['items'][1]['heading'], c[1]['items'][1]['detail'], 'renewal', None),
            (c[1]['items'][2]['heading'], c[1]['items'][2]['detail'], 'price_cycle', None),
            (c[1]['items'][3]['heading'], c[1]['items'][3]['detail'], 'terms', None),
            (c[2]['title'], c[2]['items'][3]['detail'], 'route', c[2]),
            ('앱만 삭제해도 구독은 취소되지 않아요.', c[2]['footer'].split('\n')[0], 'uninstall', None),
            (c[3]['title'], c[3]['items'][3]['detail'], 'route', c[3]),
            (c[4]['title'], c[4]['items'][1]['detail'], 'contact', c[4]['items'][1]),
            (c[4]['items'][3]['heading'], c[4]['items'][3]['detail'], 'help', c[4]['items'][3]),
        ]
        for headline, narration, kind, content in recipes:
            if (scene.headline, scene.narration) != (headline, narration):
                continue
            # Literal label guards prevent old numbers/conditions being painted
            # after the source pack itself has been edited.
            needed = {
                'hook': ('무료 체험','자동결제'),
                'calendar': ('무료 체험','날짜'),
                'renewal': ('자동결제',),
                'price_cycle': ('월·연','청구 주기'),
                'terms': ('취소','환불'),
                'uninstall': ('앱만 삭제','취소되지 않아요'),
                'contact': ('청구 업체','취소·환불','문의'),
                'help': ('1372','소비자상담센터'),
            }.get(kind, ())
            if not all(s in narration for s in needed):
                return None
            return {'kind': kind, 'content': content,
                    'headline': '앱 삭제와 구독 취소' if kind == 'uninstall' else headline}
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    return None


def draw_scene(d, spec, ink, accent):
    """All illustration pixels stay in x=80..875, y=680..1275."""
    paper, dark, teal = '#FFFFFF', '#14283A', '#007A70'
    pale, mint = '#E5EFEF', '#9DE6C5'
    def box(rect, fill=paper, radius=26):
        d.rounded_rectangle(rect, radius=radius, fill=fill)
    def text(value, rect, size=48, color=dark, lines=2):
        fitted(d, value, rect, size, fill=color, max_lines=lines, min_size=32)
    def arrow(x,y,color=teal):
        d.line((x,y,x,y+32),fill=color,width=7)
        d.polygon([(x-13,y+23),(x+13,y+23),(x,y+40)],fill=color)
    kind = spec['kind']
    if kind == 'hook':
        box((170,700,790,1235))
        box((360,725,600,744),dark,9)
        text('무료 체험',(230,815,450,85),64)
        d.line((235,935,725,935),fill=pale,width=4)
        text('자동결제?',(230,995,455,110),74,teal)
        box((570,1120,720,1190),mint,35)
        d.ellipse((650,1130,710,1180),fill=teal)
    elif kind == 'calendar':
        box((155,735,820,1180))
        box((155,735,820,840),teal)
        for x in (285,690):
            d.line((x,705,x,770),fill=accent,width=14)
        for row in range(3):
            for col in range(5):
                x,y=235+col*120,900+row*90
                d.ellipse((x-10,y-10,x+10,y+10),fill='#8FA5AD')
        d.ellipse((425,945,515,1035),outline=teal,width=9)
        text('종료일 확인',(275,1200,480,70),43,accent)
    elif kind == 'renewal':
        box((130,720,825,920))
        text('무료 체험',(190,780,560,90),63)
        arrow(475,940,accent)
        box((130,1010,825,1245),mint)
        text('유료 자동 전환',(185,1080,575,90),60)
    elif kind == 'price_cycle':
        for x in (85,500):
            box((x,780,x+370,1175))
        text('금액',(130,835,275,90),62)
        text('결제금',(130,1000,275,95),65,teal)
        text('주기',(545,835,275,90),62)
        text('월·연',(545,1000,275,95),65,teal)
    elif kind == 'terms':
        box((105,725,860,955))
        text('해지',(150,770,240,90),62,teal)
        text('어디서 취소할까?',(400,788,420,115),46)
        box((105,995,860,1225))
        text('환불',(150,1045,240,90),62,teal)
        text('조건은 무엇일까?',(400,1060,420,115),46)
    elif kind == 'route':
        card = spec['content']
        text(card['subtitle'],(95,680,765,70),40,accent)
        for j,item in enumerate(card['items']):
            y=785+j*120
            box((95,y,865,y+95))
            d.ellipse((116,y+18,175,y+77),fill=mint)
            text(str(j+1),(134,y+24,45,58),38)
            text(item['heading'],(205,y+18,625,68),48,lines=1)
            if j<3:
                d.line((480,y+96,480,y+118),fill=accent,width=5)
    elif kind == 'uninstall':
        box((190,720,765,915))
        text('앱 삭제',(330,778,400,95),66)
        d.line((225,775,280,830),fill='#C35A42',width=9)
        d.line((280,775,225,830),fill='#C35A42',width=9)
        text('≠',(420,930,140,120),100,accent)
        box((190,1080,765,1250),mint)
        text('구독 취소',(300,1125,460,95),66)
    elif kind == 'contact':
        box((135,750,820,935))
        text('청구 업체',(245,802,500,100),67)
        arrow(475,960,accent)
        box((135,1040,820,1240),mint)
        text('취소·환불 문의',(195,1100,570,95),60)
    elif kind == 'help':
        box((125,740,850,1215),mint)
        text('1372',(210,825,585,230),176,lines=1)
        text('소비자상담센터',(185,1080,610,90),56,lines=1)
