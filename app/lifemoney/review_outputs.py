#!/usr/bin/env python3
"""LifeMoney offline export inspector. Does not publish or call any API.

Uses only Python stdlib and optional ffprobe/ffmpeg tools available on PATH or
under a supplied project's bin/. Does not certify facts or speech recognition.
"""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import html
import json
import math
import shutil
import struct
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from typing import Any

VERSION = '1.3.0-workflow-review'


def item(name: str, status: str, detail: str):
    assert status in ('PASS', 'WARN', 'FAIL')
    return {'name': name, 'status': status, 'detail': detail}


def read_json(p: Path):
    try:
        obj = json.loads(p.read_text('utf-8-sig'))
        if not isinstance(obj, dict): raise ValueError('root not object')
        return obj, None
    except (OSError, json.JSONDecodeError, UnicodeError, ValueError) as e:
        return None, str(e)


def png_size(p: Path):
    try:
        with p.open('rb') as f: head = f.read(24)
    except OSError: return None
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR': return None
    w, h = struct.unpack('>II', head[16:24])
    return (w, h) if 0 < w < 100000 and 0 < h < 100000 else None


def find_exe(exe: str, project: Path | None):
    if project:
        for folder in (project / 'bin', project):
            for name in (exe + '.exe', exe):
                p = folder / name
                if p.is_file(): return str(p)
    return shutil.which(exe)


def cmd_json(exe, path):
    run = subprocess.run([exe, '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
                         capture_output=True, text=True, timeout=35)
    if run.returncode != 0: raise RuntimeError(run.stderr[-200:])
    return json.loads(run.stdout)


def ffmpeg_audio_signal(ffmpeg, video):
    # Estimate decodable PCM signal; not ASR or a listening test.
    cmd = [ffmpeg, '-hide_banner', '-nostdin', '-v', 'info', '-i', str(video), '-vn',
           '-af', 'volumedetect', '-f', 'null', '-']
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=110)
    if result.returncode: return None
    import re
    match = re.search(r'mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB', result.stderr)
    return float(match.group(1)) if match else None


def safe_child(root: Path, relative: str):
    windows = PureWindowsPath(relative)
    p = Path(relative.replace('\\', '/'))
    if windows.drive or p.is_absolute() or '..' in p.parts: return None
    out = (root / p).resolve()
    return out if out.is_relative_to(root.resolve()) else None


def inspect(path: Path, *, project=None, decode_audio=True):
    path = path.expanduser().resolve()
    if not path.exists(): raise FileNotFoundError(str(path))
    if path.is_dir():
        root = path
        videos = sorted(root.glob('youtube_shorts_*.mp4'))
        video = videos[-1] if videos else None
    else:
        if path.suffix.lower() != '.mp4': raise ValueError('MP4 영상 또는 출력 폴더를 지정해 주세요.')
        root = path.parent
        video = path
    checks = []
    add = lambda name, status, detail: checks.append(item(name, status, detail))
    add('동영상 파일 존재', 'PASS' if video and video.is_file() else 'FAIL',
        video.name if video else 'youtube_shorts_*.mp4 파일 없음')
    report_path = root / 'life_money_001_integrated_report.json'
    initial_manifest, _ = read_json(report_path) if report_path.exists() else (None, None)
    workflow_path = root / 'integrated_workflow.json'
    workflow, workflow_error = read_json(workflow_path) if workflow_path.exists() else (None, None)
    complete_integrated = report_path.exists() or workflow_path.exists()
    # Legacy desktop videos are 40-60 s; quick Shorts are 30-35 s.
    base_result_path = root / 'result.json'
    base_result, _ = read_json(base_result_path) if base_result_path.is_file() else (None, None)
    mode = base_result.get('mode') if isinstance(base_result, dict) else 'quick'
    lower, upper = (40, 60) if mode == 'legacy' else (30, 35)
    declared_silent = bool((initial_manifest and initial_manifest.get('voice_mode') == 'SILENT_PREVIEW')
                           or (base_result and base_result.get('silent_preview') is True)
                           or (workflow and workflow.get('voice_mode') == 'silent'))
    meta = None
    video_seconds = None
    if video and video.is_file():
        ffprobe = find_exe('ffprobe', project)
        if not ffprobe:
            add('FFprobe 영상 검사', 'WARN', 'ffprobe 미설치: 영상 코덱·길이 규격 검사 불가')
        else:
            try:
                meta = cmd_json(ffprobe, video)
                video_seconds = float(meta.get('format', {}).get('duration', 0))
                v = next((x for x in meta.get('streams', []) if x.get('codec_type') == 'video'), None)
                a = next((x for x in meta.get('streams', []) if x.get('codec_type') == 'audio'), None)
                add(f'영상 길이 {lower}~{upper}초', 'PASS' if lower <= video_seconds <= upper else 'FAIL', f'{video_seconds:.3f}초')
                add('1080×1920 H.264 영상', 'PASS' if v and (v.get('width'), v.get('height'), v.get('codec_name')) == (1080, 1920, 'h264') else 'FAIL',
                    f"{v.get('width')}×{v.get('height')} / {v.get('codec_name')}" if v else '영상 스트림 없음')
                add('AAC 오디오 스트림', 'PASS' if a and a.get('codec_name') == 'aac' else 'FAIL',
                    str(a.get('codec_name')) if a else '오디오 스트림 없음')
                if a and decode_audio:
                    ffmpeg = find_exe('ffmpeg', project)
                    if not ffmpeg: add('오디오 실제 신호', 'WARN', 'ffmpeg 미설치로 신호 검사 불가')
                    else:
                        volume = ffmpeg_audio_signal(ffmpeg, video)
                        if volume is None: add('오디오 실제 신호', 'WARN', '실제 오디오 신호 측정 실패')
                        elif volume <= -65: add('오디오 실제 신호', 'WARN' if declared_silent else 'FAIL',
                                                  f'평균 {volume:.1f} dBFS. ' + ('의도된 무음 시연 영상' if declared_silent else '실제 음성 영상에서 무음 의심'))
                        else: add('오디오 실제 신호', 'PASS', f'평균 {volume:.1f} dBFS (발음·자막 일치는 별도 청취 필요)')
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                add('FFprobe 영상 검사', 'FAIL', f'영상 분석 실패: {type(exc).__name__}')
    # Card manifest and metadata are only required when a FULL job folder is supplied.
    pack_path = root / 'instagram' / 'source_pack_snapshot.json'
    evidence_path = root / 'instagram' / 'evidence_map.json'
    is_job = path.is_dir() or complete_integrated or pack_path.exists() or (root / 'timeline.json').exists()
    original = None
    if is_job:
        if workflow_path.exists():
            original = workflow
            valid = bool(original and original.get('schema') == 'LM_WORKFLOW_1')
            add('통합 작업 메타데이터', 'PASS' if valid else 'FAIL',
                workflow_error or ('통합 제작 작업 기록 존재' if valid else '지원하지 않는 작업 기록'))
            if valid:
                phase = original.get('phase')
                add('통합 제작 완료 상태', 'PASS' if phase in ('OUTPUT_REVIEW', 'REVIEWED_NOT_PUBLISHED') else 'FAIL', str(phase))
        elif report_path.exists():
            original, err = read_json(report_path)
            add('통합 작업 메타데이터', 'PASS' if original else 'FAIL', err or '통합 결과 기록 존재')
        else:
            add('통합 작업 메타데이터', 'WARN', '영상 단계 결과: 통합 카드 제작 완료 기록 없음')
        if original:
            manifests = [m for m in (original, initial_manifest, base_result) if m is not None]
            if all(m.get('publish_ready') is False for m in manifests):
                add('게시 안전장치', 'PASS', '자동 게시 준비로 표시하지 않음')
            else:
                add('게시 안전장치', 'FAIL', '게시 허용 상태가 확인되지 않았거나 true로 표시됨')
            if workflow_path.exists():
                wp = original.get('pack')
                wc = wp.get('cards') if isinstance(wp, dict) else None
                valid_cards = isinstance(wc, list) and 2 <= len(wc) <= 6 and all(isinstance(c, dict) and isinstance(c.get('role'), str) for c in wc)
                expected_count = len(wc) if valid_cards else 0
                stated = [f'instagram/carousel_{i:02d}_{c["role"]}.png' for i, c in enumerate(wc, 1)] if valid_cards else []
            else:
                stated = original.get('cards', [])
                expected_count = 5
            if not isinstance(stated, list): stated = []
            existing = list((root/'instagram').glob('carousel_*.png'))
            paths = [safe_child(root, c) if isinstance(c, str) else None for c in stated]
            matched = (expected_count > 0 and len(stated) == len(existing) == expected_count
                       and None not in paths and len(set(paths)) == expected_count
                       and set(paths) == {p.resolve() for p in existing})
            add(f'카드 이미지 {expected_count}장', 'PASS' if matched else 'FAIL',
                f'원고 {expected_count}장 / 목록 {len(stated)}장 / 실제 {len(existing)}장')
            for i, card_rel in enumerate(stated):
                p = safe_child(root, card_rel) if isinstance(card_rel, str) else None
                shape = png_size(p) if p and p.exists() else None
                add(f'카드 {i+1} 크기', 'PASS' if shape == (1080, 1350) else 'FAIL',
                    str(shape) if shape else '파일 없거나 PNG 헤더가 올바르지 않음')
        else:
            cards = list((root/'instagram').glob('carousel_*.png'))
            if cards: add('카드 이미지', 'WARN', f'{len(cards)}장 발견, 통합 보고서 없어 목록 대조 불가')
        if evidence_path.exists():
            evid, err = read_json(evidence_path)
            if not evid:
                add('공식 출처 근거표', 'FAIL', err or '형식 오류')
            else:
                sources = evid.get('sources', [])
                claims = evid.get('claims', [])
                if not isinstance(sources, list): sources = []
                if not isinstance(claims, list): claims = []
                ids = {s.get('id') for s in sources if isinstance(s, dict) and isinstance(s.get('id'), str)}
                cited = sum(1 for c in claims if isinstance(c, dict) and isinstance(c.get('source_ids'), list) and c['source_ids'] and all(isinstance(x, str) and x in ids for x in c['source_ids']))
                add('근거 출처 연결', 'PASS' if claims and cited==len(claims) else 'FAIL',
                    f'총 {len(claims)}개 주장 / 근거 연결 {cited}개 / 출처 {len(sources)}개')
                # Age is not evidence validity. It is a reminder to recheck dynamic sites.
                old_sources = []
                unknown_dates = []
                today = dt.datetime.now(dt.timezone.utc).date()
                for source in sources:
                    if not isinstance(source, dict):
                        continue
                    try:
                        checked = dt.date.fromisoformat(source.get('checked_at', ''))
                        age = (today - checked).days
                        if age < 0 or age >= 30:
                            old_sources.append(f"{source.get('name',source.get('id','?'))}: {age}일")
                    except (TypeError, ValueError):
                        unknown_dates.append(source.get('name',source.get('id','?')))
                if not sources:
                    add('공식 출처 확인일 재검토', 'WARN', '출처가 없어 확인일 검사 불가')
                elif old_sources or unknown_dates:
                    add('공식 출처 확인일 재검토', 'WARN',
                        '최종 확인일 30일 이상 경과 또는 날짜 미기록: '+', '.join(old_sources + unknown_dates))
                else:
                    add('공식 출처 확인일 재검토', 'PASS', '기록된 출처 확인일이 30일 이내(사실 최신성 증명은 아님)')
                unchecked = sum(1 for c in claims if isinstance(c, dict) and c.get('verification')!='VERIFIED')
                add('게시 전 공식 자료 재확인', 'WARN', f'{unchecked}/{len(claims)}개 주장의 수동·최신성 확인 필요. 이 검사는 URL 내용을 조회하지 않음')
        else:
            add('공식 출처 근거표', 'FAIL' if complete_integrated else 'WARN', 'evidence_map.json 없음. 사실 검증 여부를 단정할 수 없음')
        if pack_path.exists():
            pack, err = read_json(pack_path)
            valid_pack = bool(pack and isinstance(pack.get('cards'), list) and pack['cards'])
            add('원본 원고 스냅샷', 'PASS' if valid_pack else ('FAIL' if complete_integrated else 'WARN'), err or '원본 카드 자료 확인')
            if workflow and valid_pack:
                add('제작 원고·저장 원고 일치', 'PASS' if workflow.get('pack') == pack else 'FAIL', '통합 작업 원고와 카드 원고 스냅샷 대조')
        else:
            add('원본 원고 스냅샷', 'FAIL' if complete_integrated else 'WARN', 'source_pack_snapshot.json 없음')
        timeline_path = root/'timeline.json'
        if timeline_path.exists():
            tm, err = read_json(timeline_path)
            if not tm: add('자막 타임라인', 'FAIL', err or '손상')
            else:
                durations, cues = tm.get('durations', []), tm.get('cues', [])
                try:
                    ds = [float(x) for x in durations]
                    valid_ds = len(ds) > 0 and all(math.isfinite(d) and d > 0 for d in ds)
                    total = sum(ds)
                    valid_cues = isinstance(cues, list) and cues and all(len(x)==3 and all(math.isfinite(float(y)) for y in x[:2]) and 0<=float(x[0])<float(x[1])<=total+0.1 for x in cues)
                    if valid_cues:
                        valid_cues = all(float(cues[i][1])<=float(cues[i+1][0])+0.05 for i in range(len(cues)-1))
                    add('자막 구간 시간 순서', 'PASS' if valid_ds and valid_cues else 'FAIL', f'{len(ds)}장면 / {len(cues)}자막')
                    if video_seconds is not None and valid_ds:
                        add('음성·영상 타임라인 길이', 'PASS' if abs(video_seconds-total)<=0.25 else 'FAIL', f'영상 {video_seconds:.3f}초 / 타임라인 {total:.3f}초')
                except (ValueError, TypeError, IndexError) as exc:
                    add('자막 타임라인', 'FAIL', f'형식 오류: {type(exc).__name__}')
        else:
            add('자막 타임라인', 'FAIL' if complete_integrated else 'WARN', 'timeline.json 없음, 실제 음성·자막 시점 일치 확인 불가')
    else:
        add('카드·근거·타임라인', 'WARN', 'MP4 단독 업로드: 원본 결과 폴더 정보가 없어 검증 제외')
    add('실제 청취·자막 내용 일치', 'WARN', '자동 전사/음소 검사가 아님. 사람의 청취로 검수 필요')
    add('내용 최신성 및 사실 검증', 'WARN', '공식 URL을 재조회하지 않았으며 게시 승인 아님')
    final = 'BLOCK' if any(x['status']=='FAIL' for x in checks) else 'REVIEW_REQUIRED'
    return {'tool': 'LifeMoney Offline Export Review Gate', 'version': VERSION,
            'generated_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'video': str(video) if video else None, 'job_folder': str(root),
            'review_scope': 'integrated_output' if complete_integrated else ('video_stage' if is_job else 'mp4_only'),
            'result': final, 'publish_ready': False, 'automatic_publication': False,
            'api_calls': 0, 'paid_api_calls': 0,
            'counts': {x: sum(y['status']==x for y in checks) for x in ('PASS','WARN','FAIL')},
            'checks': checks}


def html_report(result):
    esc = lambda x: html.escape(str(x), quote=True)
    rows = ''.join(f'<tr><td><span class="{esc(c["status"])}">{esc(c["status"])}</span></td><td>{esc(c["name"])}</td><td>{esc(c["detail"])}</td></tr>' for c in result['checks'])
    return '''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LifeMoney 제작물 자동 검수</title><style>body{font-family:Arial,'Malgun Gothic',sans-serif;background:#f5f8fc;color:#172c47;margin:0;padding:30px}main{max-width:980px;margin:auto;background:white;border-radius:16px;padding:32px;box-shadow:0 6px 24px #172c4715}h1{font-size:24px}p{line-height:1.65}.summary{font-size:18px;font-weight:bold}table{width:100%;border-collapse:collapse;margin-top:18px}td,th{text-align:left;border-bottom:1px solid #e1e7ed;padding:12px;vertical-align:top}.PASS,.WARN,.FAIL{font-weight:700}.PASS{color:#127343}.WARN{color:#986318}.FAIL{color:#b42318}.small{color:#58708a;font-size:13px}a{color:#0969da}</style></head><body><main><h1>LifeMoney AI Factory · 제작물 자동 검수</h1>'''+f'<p class="summary">결과: {esc(result["result"])} · PASS {result["counts"]["PASS"]} / WARN {result["counts"]["WARN"]} / FAIL {result["counts"]["FAIL"]}</p><p>자동 게시: 비활성 · 이번 검수의 유료 API 호출: 0회 (원본 제작 비용과 별개)</p><p class="small">검수 파일: {esc(result["video"])}<br>게시 승인 아님. 팩트 최신성·청취·시각 품질은 사람이 별도 확인해야 함.</p><table><thead><tr><th>상태</th><th>검사 항목</th><th>결과</th></tr></thead><tbody>{rows}</tbody></table></main></body></html>'


def run(argv=None):
    parser = argparse.ArgumentParser(description='LifeMoney 출력물 오프라인 자동 검수 (API·자동 게시 없음)')
    parser.add_argument('path', type=Path, help='MP4 영상 파일 또는 해당 작업 결과 폴더')
    parser.add_argument('--project', type=Path, default=None, help='FFmpeg가 포함된 LifeMoney 프로그램 폴더')
    parser.add_argument('--out', type=Path, default=None, help='검수 보고서 저장 폴더')
    parser.add_argument('--skip-audio-decode', action='store_true')
    args = parser.parse_args(argv)
    try: result = inspect(args.path, project=args.project, decode_audio=not args.skip_audio_decode)
    except (OSError, ValueError) as exc:
        print(f'검수 실패: {exc}', file=sys.stderr)
        return 2
    dest = args.out or (args.path if args.path.is_dir() else args.path.parent)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/'lifemoney_review_report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n', encoding='utf-8')
    (dest/'lifemoney_review_report.html').write_text(html_report(result),encoding='utf-8')
    print(json.dumps({'result':result['result'], 'counts':result['counts'], 'html':str(dest/'lifemoney_review_report.html')},ensure_ascii=False))
    return 0 if result['result']=='REVIEW_REQUIRED' else 1


if __name__=='__main__': sys.exit(run())
