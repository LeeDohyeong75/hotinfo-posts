"""기본 남색 카드 템플릿. 신규 템플릿은 이 모듈에 분리하여 추가합니다."""
from pathlib import Path
from .graphics import canvas,font,fitted

def render_instagram(plan,path:Path):
    im,d,accent=canvas(1080,1350,plan.topic.kind)
    d.text((70,80),'LIFEMONEY  |  '+plan.topic.kind,font=font(32,True),fill=accent)
    d.text((70,180),'오늘의 한 장',font=font(36,True),fill=accent)
    fitted(d,plan.topic.title,(70,250,940,285),76,max_lines=3,min_size=40)
    for i,p in enumerate(plan.topic.points[:3]):
        y=570+i*195
        d.rounded_rectangle((65,y,1015,y+177),radius=22,fill=(245,250,252))
        d.text((93,y+45),str(i+1),font=font(40,True),fill=(30,90,110))
        fitted(d,p,(180,y+22,795,138),38,fill=(27,51,72),max_lines=3,min_size=26)
    d.text((73,1180),'제작일 '+plan.created_at[:10]+' · 정보 기준일은 원문 확인',font=font(27),fill='white')
    d.text((73,1220),f'근거 URL {len(plan.topic.sources)}개 · 상세 출처: 동봉 설명 파일',font=font(27),fill='white')
    if plan.topic.demo:d.text((73,1260),'DEMO | 출처 검증되지 않은 시연용',font=font(27,True),fill=(255,217,161))
    path.parent.mkdir(parents=True,exist_ok=True);im.save(path,optimize=True);return path

