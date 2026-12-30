"""Review-only, offline LifeMoney 001 combined carousel and short-video maker.

Uses the existing user-approved, provenance-linked Pilot 18 pack verbatim.
No network, cloud TTS, AI rewriting, publishing, or automatic fact approval.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from dataclasses import asdict
import json
import shutil
import threading

from PIL import Image

from .core import Topic, Scene, Plan, verify_structure
from .evidence_studio import save_evidence_carousel, validate_pack
from .video import produce, probe_video


PACK_FILE = Path('quality_examples/lifemoney_001_subscription.json')
COVER_ART = Path('quality_examples/assets/subscription_hero.png')


def approved_shorts_plan(pack: dict) -> Plan:
    """Make one 32s review script from exact approved card copy only."""
    cards, sources, _ = validate_pack(pack)
    if len(cards) != 5 or pack.get('id') != 'LIFEMONEY-001':
        raise ValueError('LifeMoney 001 승인된 5장 자료팩만 사용합니다.')

    # Every on-screen action and spoken sentence below is drawn from the exact
    # already-approved cards, rather than newly generated factual statements.
    intro = (cards[0]['eyebrow'].strip() + ' ' + cards[0]['title'].strip())
    source_rows = [
        (cards[1]['items'][0]['heading'], cards[1]['items'][0]['detail'], 'calendar'),
        (cards[1]['items'][1]['heading'], cards[1]['items'][1]['detail'], 'checklist'),
        (cards[1]['items'][2]['heading'], cards[1]['items'][2]['detail'], 'checklist'),
        (cards[1]['items'][3]['heading'], cards[1]['items'][3]['detail'], 'caution'),
        (cards[2]['title'], cards[2]['items'][3]['detail'], 'search'),
        ('앱만 삭제해도 구독은 취소되지 않아요.', cards[2]['footer'].split('\n')[0], 'caution'),
        (cards[3]['title'], cards[3]['items'][3]['detail'], 'search'),
        (cards[4]['title'], cards[4]['items'][1]['detail'], 'help'),
        (cards[4]['items'][3]['heading'], cards[4]['items'][3]['detail'], 'help'),
    ]
    scenes=[Scene('시작', cards[0]['title'], intro, 'question')]
    for heading,narration,visual in source_rows:
        scenes.append(Scene('확인', heading, narration, visual))
    points=[scene.narration for scene in scenes[1:]]
    urls=[s['url'] for s in sources.values()]
    topic=Topic(str(pack['topic']), points, urls, '생활경제', True)
    status, warnings=verify_structure(topic)
    if status=='BLOCK':
        raise ValueError('승인된 001 원고 구조 검사 실패: '+' / '.join(warnings))
    # Video's numeric fidelity check is performed against *all* original script
    # points, including any helpline number. Nothing is silently added.
    return Plan(topic, scenes, status, warnings, datetime.now(timezone.utc).isoformat(), mode='quick')


def make_approved_001(project_root: Path, output_root: Path, *,
                      silent: bool = True, render_size=(1080,1920),
                      cancel: threading.Event | None = None, progress=None,
                      sapi_rate: int = 0, tts_engine: str = 'sapi',
                      google_project: str = '', cloud_limit_usd: float = 0,
                      cloud_approved: bool = False, cloud_user_dir=None) -> Path:
    """Produce 5 cards + short video in ONE new job folder, without modifying old jobs.

    silent=False enables the existing Windows SAPI or Google Neural2 pipeline.
    Google remains blocked unless the caller confirms each paid request, and the
    existing monthly usage ledger, authentication and timing checks are enforced.
    """
    project_root=Path(project_root).resolve()
    output_root=Path(output_root).resolve()
    pack_path=project_root/PACK_FILE
    art_path=project_root/COVER_ART
    if not pack_path.is_file() or not art_path.is_file():
        raise FileNotFoundError('LifeMoney 001 승인 원고 또는 표지 자산이 없습니다. 기존 설치 자료를 확인하세요.')
    pack=json.loads(pack_path.read_text(encoding='utf-8'))
    cards,sources,claims=validate_pack(pack)
    if len(cards)!=5:
        raise ValueError('승인된 LifeMoney 001 자료팩에 5장이 있어야 합니다.')
    plan=approved_shorts_plan(pack)
    if cancel and cancel.is_set():
        raise InterruptedError('작업이 시작되기 전에 취소되었습니다.')
    if progress:progress('LifeMoney 001 · 승인 5장 + 32초 쇼츠 제작 시작 · 자동 게시 없음')
    # The per-request cost confirmation happens in the caller's UI; the
    # producer additionally rejects calls without cloud_approved=True.
    if not silent and tts_engine.startswith('google') and not cloud_approved:
        raise PermissionError('유료 Google 음성 합성은 건별 승인 없이는 실행하지 않습니다.')
    job=produce(plan, output_root, project_root,
                silent_preview=silent, target_seconds=32,
                render_size=tuple(render_size), fps=24,
                tts_engine=tts_engine, speech_rate=sapi_rate,
                google_project=google_project, cloud_limit_usd=cloud_limit_usd,
                cloud_approved=cloud_approved, cloud_user_dir=cloud_user_dir,
                cancel=cancel, progress=progress)
    if cancel and cancel.is_set():
        raise InterruptedError('영상 생성 후 취소되어 카드 제작을 중단했습니다.')
    # save_evidence_carousel creates its own new job; move ONLY the new carousel
    # subfolder into the newly rendered video job, leaving all prior jobs untouched.
    child=None
    try:
        if progress:progress('LifeMoney 001 · 승인 원고 카드 5장과 출처표 생성')
        generated=save_evidence_carousel(pack,job,art_path)
        child=generated.parent
        desired=job/'instagram'
        if desired.exists():
            raise RuntimeError('신규 작업 폴더 내 instagram 경로 충돌: 기존 자료 보존')
        generated.rename(desired)
        # Removing only the empty temp folder that was created by this call.
        child.rmdir()
        expected=[desired/f'carousel_{i:02d}_{cards[i-1]["role"]}.png' for i in range(1,6)]
        if not all(p.is_file() for p in expected):
            raise RuntimeError('카드 이미지 5장이 모두 생성되지 않았습니다.')
        for p in expected:
            with Image.open(p) as im:
                if im.size!=(1080,1350):
                    raise RuntimeError(f'카드 크기 검사 실패: {p.name} {im.size}')
        video=job/f'youtube_shorts_{render_size[0]}x{render_size[1]}.mp4'
        if not video.is_file() or video.stat().st_size<10_000:
            raise RuntimeError('쇼츠 영상 파일이 없거나 비정상적으로 작습니다.')
        metadata=json.loads((desired/'carousel_metadata.json').read_text(encoding='utf-8'))
        if metadata.get('publish_ready') is not False:
            raise RuntimeError('검토 필요 상태가 보존되지 않았습니다.')
        proof=json.loads((desired/'evidence_map.json').read_text(encoding='utf-8'))
        if len(proof.get('claims',[]))!=len(claims):
            raise RuntimeError('원문 근거 연결이 누락되었습니다.')
        # Built-in FFprobe is best-effort, and offline video metadata is never
        # promoted to an unverified success claim.
        probe=probe_video(video)
        duration=None
        try:duration=float(probe.get('format',{}).get('duration'))
        except (ValueError,TypeError,AttributeError):pass
        if duration is not None and not 30<=duration<=35:
            raise RuntimeError(f'30~35초 영상 길이 기준 위반: {duration:.2f}초')
        manifest={
            'version':'LIFEMONEY_001_COMBINED_DEMO_1',
            'status':'REVIEW_REQUIRED', 'publish_ready':False,
            'automatic_fact_verification':False,'automatic_publication':False,
            'paid_api_calls':1 if (not silent and tts_engine.startswith('google')) else 0,
            'voice_mode':'SILENT_PREVIEW' if silent else ('GOOGLE_NEURAL2_A' if tts_engine=='google_neural2_a' else 'WINDOWS_SAPI_LOCAL'),
            'source_pack_id':pack['id'],'approved_card_count':len(cards),
            'evidence_claim_count':len(claims),
            'cards':[str(p.relative_to(job)) for p in expected],
            'shorts_video':str(video.relative_to(job)),
            'video_duration_seconds':duration,
            'video_resolution':list(render_size),
            'evidence_map':'instagram/evidence_map.json',
            'source_pack':'instagram/source_pack_snapshot.json',
            'generated_at':datetime.now(timezone.utc).isoformat(),
            'note':'승인 001 원고 기반 검토용 제작. 내용 최신성·음성 청취·게시 승인은 별도 확인.',
        }
        (job/'life_money_001_integrated_report.json').write_text(
            json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if progress:progress('완료: 카드 5장 + 32초 쇼츠 + 출처 근거표 · 게시 전 검토 필수')
        # LIFEMONEY_AUTO_OFFLINE_REVIEW_V1: re-check after cards/source map exist.
        from .auto_review_hook import run_review
        run_review(job, project_root, progress)
        return job
    except Exception:
        # The existing video job is kept for troubleshooting, but never marked
        # publish-ready. Never delete a user's pre-existing work folder.
        (job/'life_money_001_integrated_failed.txt').write_text(
            '통합 시연 미완료. 기존 작업과 자동 게시 상태는 변경되지 않았습니다.\n',encoding='utf-8')
        raise
