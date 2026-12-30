"""Persistent review workflow over existing Pilot21 and approved renderers.
No network on open/resume, no automatic fact approval or publication.
"""
from pathlib import Path
from datetime import datetime, timezone
from copy import deepcopy
import hashlib,json,uuid,threading
from PIL import Image
from .core import Topic,Scene,Plan,verify_structure
from .evidence_studio import validate_pack,save_evidence_carousel
from .integrated_001 import approved_shorts_plan
from .video import produce,probe_video

IDEAS=('무료 체험 후 자동결제 확인 방법','전기요금 절약과 혜택 확인 방법','휴대폰 통신비와 선택약정 확인 방법')

def fingerprint(pack):
    return hashlib.sha256(json.dumps(pack,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def draft_plan(pack):
    cards,sources,claims=validate_pack(pack)
    if pack.get('id')=='LIFEMONEY-001':return approved_shorts_plan(pack)
    # Select complete sourced sentences; never invent, trim or pad to a scene quota.
    chosen=[]
    for card in cards[1:]:
        if card['items']:chosen.append(card['items'][0])
    for card in cards[1:]:
        for item in card['items']:
            if len(chosen)>=8:break
            if item not in chosen:chosen.append(item)
    chosen=chosen[:8]
    scenes=[Scene('도입',cards[0]['title'],cards[0]['title'],'question')]
    for item in chosen:scenes.append(Scene('실천',item['heading'],item['detail'],'checklist'))
    topic=Topic(pack['topic'],[s.narration for s in scenes], [s['url'] for s in sources.values()], '생활경제',False)
    status,warnings=verify_structure(topic)
    if status=='BLOCK':raise ValueError(' / '.join(warnings))
    return Plan(topic,scenes,status,warnings,datetime.now(timezone.utc).isoformat(),mode='quick')

class Workflow:
    def __init__(self,root,project,session=None):
        self.root=Path(root);self.project=Path(project);self.root.mkdir(parents=True,exist_ok=True)
        if session:
            self.path=Path(session).resolve()
            if self.path.parent!=self.root.resolve():raise ValueError('통합 작업 폴더의 기록만 불러올 수 있습니다.')
            self.state=json.loads(self.path.read_text(encoding='utf-8'))
            if self.state.get('schema')!='LM_WORKFLOW_1':raise ValueError('지원하지 않는 작업 기록입니다.')
            if self.state.get('pack'):validate_pack(self.state['pack'])
            if self.state['phase']=='RUNNING':self.state['phase']='INTERRUPTED';self.state['error']='이전 작업이 중단되었습니다. 유료 요청을 자동 재시도하지 않습니다.';self.save()
        else:
            self.path=self.root/(uuid.uuid4().hex+'.json')
            self.state={'schema':'LM_WORKFLOW_1','phase':'IDEA','topic':'','pack':None,'evidence_status':'BLOCK','output':None,'events':[],'publish_ready':False}
            self.save()
    def save(self):
        self.state['publish_ready']=False
        temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(self.path)
    def event(self,message):
        self.state['events'].append({'time':datetime.now(timezone.utc).isoformat(),'message':message});self.save()
    def set_pack(self,pack,*,evidence_status='WARN',report=None):
        validate_pack(pack)
        self.state.update(pack=deepcopy(pack),topic=pack['topic'],evidence_status=evidence_status,
            report=deepcopy(report),phase='DRAFT_REVIEW',approved_digest=None,output=None,human_review=None,error=None)
        plan=draft_plan(pack);self.state['script']=plan.to_dict();self.event('원문 연결 원고 구성 · 사용자 검토 필요')
    def approve_draft(self):
        if not self.state.get('pack'):raise ValueError('검토할 원고가 없습니다.')
        if self.state['evidence_status']=='BLOCK':raise ValueError('근거 BLOCK: 공식자료를 추가 확인하세요.')
        self.state['approved_digest']=fingerprint(self.state['pack']);self.state['phase']='READY';self.save()
    def render(self,*,mode='silent',cancel=None,progress=None,google_project='',budget=0,cloud_approved=False,user_data=None,render_size=(1080,1920)):
        if mode not in ('silent','sapi','google_neural2_a'):raise ValueError('지원하지 않는 음성 모드')
        if mode=='google_neural2_a' and not cloud_approved:raise PermissionError('이번 유료 API 요청 승인이 필요합니다.')
        if self.state.get('approved_digest')!=fingerprint(self.state.get('pack')):raise ValueError('원고 변경 후 다시 검토해야 합니다.')
        if self.state['evidence_status']=='BLOCK':raise ValueError('근거 BLOCK: 제작 보류')
        if cancel and cancel.is_set():raise InterruptedError('제작 취소')
        self.state.update(phase='RUNNING',error=None,output=None,human_review=None);self.save()
        def status(message):
            self.event(message)
            if progress:progress(message)
            if cancel and cancel.is_set():raise InterruptedError('사용자가 중지했습니다.')
        try:
            pack=deepcopy(self.state['pack']);plan=draft_plan(pack)
            # Exactly the existing audio/timing engine; never request another voice on failure.
            job=produce(plan,self.root.parent/'outputs',self.project,silent_preview=(mode=='silent'),
                target_seconds=32,render_size=render_size,fps=24,tts_engine='sapi' if mode=='silent' else mode,
                google_project=google_project,cloud_limit_usd=budget,cloud_approved=cloud_approved,
                cloud_user_dir=user_data,cancel=cancel,progress=status)
            self.state['partial_output']=str(job);self.save()
            status('승인 템플릿 카드 제작')
            art=self.project/'quality_examples/assets/subscription_hero.png' if pack.get('id')=='LIFEMONEY-001' else None
            generated=save_evidence_carousel(pack,job,art);parent=generated.parent
            generated.rename(job/'instagram');parent.rmdir()
            cards=list((job/'instagram').glob('carousel_*.png'))
            if len(cards)!=len(pack['cards']):raise RuntimeError('카드 개수 검사 실패')
            for p in cards:
                with Image.open(p) as im:
                    if im.size!=(1080,1350):raise RuntimeError('카드 규격 검사 실패')
            video=job/f'youtube_shorts_{render_size[0]}x{render_size[1]}.mp4'
            probe=probe_video(video)
            if not 30<=float(probe['format']['duration'])<=35:raise RuntimeError('영상 길이 검사 실패')
            if not (job/'subtitles.srt').exists():
                if not list(job.glob('*.srt')):raise RuntimeError('SRT 파일 누락')
            status('품질 검사 완료 · 최종 사용자 검수 대기')
            self.state.update(phase='OUTPUT_REVIEW',output=str(job),voice_mode=mode)
            self.save()
            (job/'integrated_workflow.json').write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8')
            # LIFEMONEY_AUTO_OFFLINE_REVIEW_V2: all cards and evidence now exist.
            from .auto_review_hook import run_review
            run_review(job, self.project, progress)
            return job
        except Exception as exc:
            self.state.update(phase='CANCELLED' if isinstance(exc,InterruptedError) else 'FAILED',error=str(exc))
            self.save();raise
    def review_output(self,visual,voice):
        if self.state['phase']!='OUTPUT_REVIEW':raise ValueError('검수 가능한 결과물이 없습니다.')
        if not visual or (self.state.get('voice_mode')!='silent' and not voice):raise ValueError('화면 및 실제 음성 검수가 필요합니다.')
        self.state['human_review']={'visual':bool(visual),'voice':bool(voice),'silent_preview':self.state.get('voice_mode')=='silent'}
        self.state['phase']='REVIEWED_NOT_PUBLISHED';self.save()
        # Explicitly remains separate from factual currency and publishing permission.
        (Path(self.state['output'])/'integrated_workflow.json').write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8')
