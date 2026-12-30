from __future__ import annotations
from dataclasses import dataclass, field, asdict
from pathlib import Path
from datetime import datetime, timezone
import re
import json

@dataclass
class Topic:
    title: str
    points: list[str]
    sources: list[str] = field(default_factory=list)
    kind: str = "생활경제"
    demo: bool = False

@dataclass
class Scene:
    label: str
    headline: str
    narration: str
    visual: str = "checklist"

@dataclass
class Plan:
    topic: Topic
    scenes: list[Scene]
    status: str
    warnings: list[str]
    created_at: str
    mode: str = "legacy"

    def to_dict(self):
        return asdict(self)


def load_samples(project_root: Path) -> list[Topic]:
    records = json.loads((project_root / 'data' / 'samples.json').read_text(encoding='utf-8'))
    return [Topic(**rec) for rec in records]


def verify_structure(topic: Topic) -> tuple[str,list[str]]:
    """Only static preflight checks. NOT online fact verification."""
    errors = []
    if not topic.title.strip():
        errors.append('제목이 비어 있습니다.')
    if len([x for x in topic.points if x.strip()]) < 3:
        errors.append('핵심 내용은 최소 세 줄이 필요합니다.')
    if any(len(x) > 240 for x in topic.points):
        errors.append('핵심 내용 중 너무 긴 문장이 있습니다(240자 초과).')
    if errors:
        return 'BLOCK', errors
    if topic.demo:
        return 'DEMO', ['시연용 예시입니다. 출처·최신성을 검증한 정보가 아닙니다.']
    # Basic numbers only: don't let substantial numeric claims pass without a URL.
    has_numbers = bool(re.search(r'\d[\d,.]*(?:\s*[%원년월일배]|\s*만원)', ' '.join([topic.title]+topic.points)))
    has_url = any(re.match(r'^https?://\S+$', u.strip()) for u in topic.sources)
    if has_numbers and not has_url:
        return 'BLOCK', ['숫자·금액·비율 주장에 근거 URL이 없습니다. 출처를 입력해 주세요.']
    if not has_url:
        return 'WARN', ['근거 URL이 없습니다. 확인 후 시연용으로만 이용하세요.']
    return 'WARN', ['출처 URL을 입력했지만 원문 확인·교차검증은 아직 구현되지 않았습니다. 직접 검토해야 합니다.']


def compose_plan(topic: Topic, edited_narrations: list[str] | None = None) -> Plan:
    status, warnings = verify_structure(topic)
    if status == 'BLOCK':
        raise ValueError('제작 차단: ' + ' '.join(warnings))
    points = [p.strip() for p in topic.points if p.strip()][:3]
    title = topic.title.strip()
    # Card copy summarizes the subject; only the subtitle carries full narration.
    def headline(point):
        summaries=[
            (('통신비','구독','목록'),'통신비·구독 결제 목록 만들기'),
            (('이용하지','해지'),'쓰지 않는 서비스와 해지 조건 확인'),
            (('할인','약정'),'할인 종료일과 약정 함께 비교'),
            (('결제 수단','한곳'),'결제 내역 한곳에 모으기'),
            (('식비','교통비','분류'),'큰 지출 항목부터 분류하기'),
            (('일주일','우선순위'),'주간 지출과 다음 주 계획 점검'),
        ]
        for keys,value in summaries:
            if all(key in point for key in keys):return value
        # Keep a complete phrase for unfamiliar topics; never cut off at N words.
        point=re.sub(r'(해 보세요|살펴보세요|확인하세요)\.$','',point).strip()
        return point or '내용을 확인하세요'
    scenes = [Scene('시작', title, f'{title}. 지금 확인해 볼까요?')]
    scenes += [Scene('점검', headline(p), p) for p in points]
    scenes += [Scene('정리', '작은 점검부터 시작하세요',
                     '오늘 살펴본 항목 중 하나부터 확인해 보세요. 필요한 내용은 저장해 두고, 적용 조건도 함께 확인하세요.')]
    if edited_narrations is not None:
        if len(edited_narrations) != len(scenes) or any(not s.strip() for s in edited_narrations):
            raise ValueError('수정 원고는 5개 장면 각각에 한 문단이 필요합니다.')
        for scene, narration in zip(scenes, edited_narrations):
            scene.narration = narration.strip()
    return Plan(topic, scenes, status, warnings, datetime.now(timezone.utc).isoformat())


def caption(plan: Plan) -> str:
    lines = [plan.topic.title, '', *[f'✅ {s}' for s in plan.topic.points[:3]], '',
             '※ 게시 전 출처와 적용 조건을 반드시 확인해 주세요.']
    if plan.topic.demo:
        lines.insert(0, '[시연용 예시 / 사실검증 미완료]')
    if plan.topic.sources:
        lines += ['', '참고 URL:', *plan.topic.sources]
    lines += ['', '#생활경제 #생활정보 #생활팁']
    return '\n'.join(lines)


def parse_points(text: str) -> list[str]:
    return [re.sub(r'^\s*(?:\d+[.)]|[-•])\s*', '', v).strip() for v in text.splitlines() if v.strip()]


def compose_shorts_plan(topic,edited_narrations=None):
    """B mode; curated demo wording only matches the unchanged source points."""
    base=compose_plan(topic)
    presets=json.loads((Path(__file__).resolve().parents[1]/'data'/'shorts_scripts.json').read_text(encoding='utf-8'))
    preset=next((p for p in presets if p['points']==topic.points[:3]),None)
    if preset:
        scenes=[Scene(**s) for s in preset['scenes']]
    else:
        from .shortform_editor import build_subscription_shortform
        scenes=build_subscription_shortform(topic)
        if scenes is None:
            from .shortform_editor import build_expense_shortform
            scenes=build_expense_shortform(topic)
        if scenes is None:
            scenes=[Scene('시작',topic.title,'이 항목, 확인해 보셨나요?','question')]
            for point in topic.points[:3]:
                # Split at a phrase boundary; no invented facts to pad the scene count.
                words=point.split();split=None
                candidates=[i for i in range(2,len(words)-1) if words[i-1].endswith(('는','면','때','고','와','과','을','를'))]
                if len(point)>=28 and candidates:split=min(candidates,key=lambda i:abs(len(' '.join(words[:i]))-len(point)*.5))
                fragments=[' '.join(words[:split]),' '.join(words[split:])] if split else [point]
                for j,fragment in enumerate(fragments):
                    scenes.append(Scene('확인' if j==0 else '실천',fragment,fragment,'checklist' if j==0 else 'search'))
            scenes.append(Scene('정리','조건까지 확인하고 저장','적용 조건을 확인하고, 필요한 내용은 저장하세요.','summary'))
    if edited_narrations is not None:
        if len(edited_narrations)!=len(scenes) or any(not x.strip() for x in edited_narrations):
            raise ValueError(f'현재 B형 원고는 {len(scenes)}줄이 필요합니다. 기본 원고 채우기를 이용하세요.')
        for scene,text in zip(scenes,edited_narrations):scene.narration=text.strip()
    base.scenes=scenes;base.mode='quick'
    if not 7<=len(scenes)<=10:base.warnings.append('입력 정보가 짧아 7장면 미만으로 구성했습니다. 의미 없는 장면은 추가하지 않았습니다.')
    return base
