"""Opt-in Google Neural2 TTS. Never invokes the network without explicit consent.

Single SSML request with marks at the beginning of every visible subtitle chunk.
No faux timestamps: absent/inconsistent markers cause a hard failure.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
import json
import math
import os
from pathlib import Path
import re
import threading
import urllib.error
import urllib.request
import uuid

from .speech import wav_metrics
from .timing import full_script, locate_chunks

NEURAL2_USD_PER_CHAR = Decimal('0.000016')
GOOGLE_ENDPOINT = 'https://texttospeech.googleapis.com/v1beta1/text:synthesize'
VOICES = {'ko-KR-Neural2-A', 'ko-KR-Neural2-C'}
_LEDGER_LOCK = threading.RLock()


def build_request(scenes, wrap, *, voice='ko-KR-Neural2-A', speaking_rate=1.0):
    if voice not in VOICES:
        raise ValueError('등록되지 않은 Google Neural2 음성입니다.')
    if not 0.8 <= speaking_rate <= 1.2:
        raise ValueError('Google 말하기 속도는 0.8~1.2만 허용합니다.')
    source, spans = full_script(scenes)
    if not source.strip():
        raise ValueError('비어 있는 원고는 합성하지 않습니다.')
    marks = []
    pieces = []
    cue_id = 0
    cue_specs = []
    scene_ids = []
    for scene_index, scene in enumerate(scenes):
        clean = ' '.join(scene.narration.split())
        chunks = wrap(clean)
        offsets = locate_chunks(clean, chunks)
        scene_ids.append(f'cue_{cue_id:03d}')
        starts = []
        for chunk, (start, end) in zip(chunks, offsets):
            ident = f'cue_{cue_id:03d}'
            cue_id += 1
            starts.append((start, ident, chunk))
            cue_specs.append({'name': ident, 'text': chunk, 'scene': scene_index})
            marks.append(ident)
        cursor = 0
        for start, ident, chunk in starts:
            if start < cursor:
                raise ValueError('원고 청크의 위치가 겹칩니다.')
            pieces.append(escape(clean[cursor:start], quote=True))
            pieces.append(f'<mark name="{ident}"/>')
            cursor = start
        pieces.append(escape(clean[cursor:], quote=True))
        if scene_index < len(scenes)-1:
            pieces.append(' ')
    ssml = '<speak>' + ''.join(pieces) + '</speak>'
    if len(ssml.encode('utf-8')) > 4800:
        raise ValueError('Google 합성 요청 5,000바이트 한도에 가까운 원고입니다. 원고를 짧게 해 주세요.')
    request = {
        'input': {'ssml': ssml},
        'voice': {'languageCode': 'ko-KR', 'name': voice},
        'audioConfig': {'audioEncoding': 'LINEAR16', 'speakingRate': speaking_rate},
        'enableTimePointing': ['SSML_MARK'],
    }
    return {'request': request, 'source': source, 'scene_ids': scene_ids,
            'cue_specs': cue_specs, 'marks': marks, 'billable_upper_chars': len(ssml),
            'estimated_max_usd': str(NEURAL2_USD_PER_CHAR*len(ssml)),
            'calls': 1, 'voice': voice}


def estimate(plan, wrap, voice='ko-KR-Neural2-A', rate=1.0):
    return build_request(plan.scenes, wrap, voice=voice, speaking_rate=rate)


def ledger_file(user_data_dir: Path):
    return Path(user_data_dir)/'cloud_tts_usage.json'


def _load_ledger(path):
    if not path.exists():
        return {'version': 1, 'entries': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('entries'), list):
        raise ValueError('Google 사용량 파일이 손상되어 비용 제한을 확인할 수 없습니다.')
    return data


def _save_ledger(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def spending_this_month(path, now=None):
    now = now or datetime.now(timezone.utc)
    data = _load_ledger(Path(path))
    ym = now.strftime('%Y-%m')
    # Include failed/unknown requests conservatively; cannot prove no charge.
    return sum((Decimal(str(e['max_usd'])) for e in data['entries'] if e.get('month')==ym), Decimal('0'))


def reserve_request(path, estimated_usd, month_limit_usd):
    estimated_usd = Decimal(str(estimated_usd))
    month_limit_usd = Decimal(str(month_limit_usd))
    if month_limit_usd <= 0:
        raise PermissionError('Google 월 사용 한도가 0달러입니다. 사용자가 먼저 한도를 설정해야 합니다.')
    if estimated_usd <= 0 or not estimated_usd.is_finite() or not month_limit_usd.is_finite():
        raise ValueError('Google 합성 예상 비용 또는 예산이 올바르지 않습니다.')
    with _LEDGER_LOCK:
        path = Path(path)
        data = _load_ledger(path)
        now = datetime.now(timezone.utc)
        month = now.strftime('%Y-%m')
        used = sum((Decimal(str(e['max_usd'])) for e in data['entries'] if e.get('month')==month), Decimal('0'))
        if used+estimated_usd > month_limit_usd:
            raise PermissionError(f'이 PC의 Google Neural2 월 설정 한도를 초과합니다. 기록액 ${used}, 요청 상한 ${estimated_usd}, 설정 한도 ${month_limit_usd}.')
        rid = uuid.uuid4().hex
        data['entries'].append({'id': rid, 'month': month, 'time': now.isoformat(),
                                'max_usd': str(estimated_usd), 'status': 'UNKNOWN'})
        _save_ledger(path, data)
        return rid


def record_result(path, rid, status):
    if status not in {'SUCCESS', 'UNKNOWN'}:
        raise ValueError('검증되지 않은 결제 상태')
    with _LEDGER_LOCK:
        data = _load_ledger(Path(path))
        for entry in data['entries']:
            if entry['id']==rid:
                entry['status']=status
                _save_ledger(Path(path), data)
                return
        raise ValueError('비용 예약 내역을 찾을 수 없습니다.')


def _authorized_google_request(body, project_id, *, cancel=None):
    """The only network function. Called only after explicit UI approval + budget reserve.
    ADC/impersonated account is managed by Google, not by this application's config.
    """
    if cancel is not None and cancel.is_set():
        raise InterruptedError('사용자가 작업을 취소했습니다. 유료 API를 호출하지 않았습니다.')
    if not re.fullmatch(r'[a-z][a-z0-9-]{3,61}[a-z0-9]', project_id):
        raise ValueError('Google Cloud 할당량 프로젝트 ID를 입력해야 합니다.')
    try:
        import google.auth
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise RuntimeError('Google 인증 라이브러리가 없습니다. install_windows.bat를 다시 실행하세요.') from exc
    creds, _ = google.auth.default(
        scopes=['https://www.googleapis.com/auth/cloud-platform'], quota_project_id=project_id)
    if not creds.valid:
        creds.refresh(Request())
    # Do not persist / log secrets or token-bearing request objects.
    payload = json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(GOOGLE_ENDPOINT, data=payload, method='POST', headers={
        'Content-Type': 'application/json; charset=utf-8',
        'Authorization': 'Bearer '+creds.token,
        'x-goog-user-project': project_id,
    })
    try:
        with urllib.request.urlopen(req, timeout=75) as response:
            result = json.loads(response.read(12_000_000).decode('utf-8'))
    except urllib.error.HTTPError as exc:
        # Do not echo full remote responses (could include untrusted/sensitive payload).
        raise RuntimeError(f'Google TTS 요청 실패: HTTP {exc.code}. Google Cloud 프로젝트·결제·권한·할당량을 확인하세요.') from None
    except urllib.error.URLError:
        raise RuntimeError('Google TTS 연결 실패. 네트워크 및 인증 환경을 확인하세요.') from None
    return result


def parse_result(result, spec, path):
    if not isinstance(result, dict) or 'audioContent' not in result:
        raise RuntimeError('Google TTS 응답에 음성 데이터가 없습니다.')
    try:
        wav_bytes = base64.b64decode(result['audioContent'], validate=True)
    except (ValueError, TypeError) as exc:
        raise RuntimeError('Google TTS 음성 데이터가 유효하지 않습니다.') from exc
    # PCM WAV with header, not raw PCM data.
    import io, wave
    try:
        with wave.open(io.BytesIO(wav_bytes), 'rb') as wav:
            if wav.getsampwidth()!=2 or wav.getframerate()<=0 or wav.getnchannels()!=1:
                raise RuntimeError('Google WAV 형식이 예상과 다릅니다.')
            duration = wav.getnframes()/wav.getframerate()
    except (wave.Error, EOFError) as exc:
        raise RuntimeError('Google에서 WAV 파일을 받지 못했습니다.') from exc
    markers = {}
    for item in result.get('timepoints', []):
        name = item.get('markName')
        if name in markers:
            raise RuntimeError('Google 자막 시점 표시가 중복됐습니다.')
        markers[name] = float(item['timeSeconds'])
    expected = spec['marks']
    if set(markers) != set(expected) or len(markers)!=len(expected):
        raise RuntimeError('Google TTS가 모든 SSML_MARK 시점을 제공하지 않았습니다. 임의의 자막 시간을 만들지 않습니다.')
    if not all(math.isfinite(markers[k]) and 0<=markers[k]<duration for k in expected):
        raise RuntimeError('Google TTS 자막 시점이 실제 WAV 범위를 벗어났습니다.')
    starts = [markers[k] for k in expected]
    if any(b-a < .12 for a,b in zip(starts,starts[1:])):
        raise RuntimeError('Google TTS 자막 위치가 역전되었거나 너무 촘촘합니다.')
    scene_starts = [markers[k] for k in spec['scene_ids']]
    boundaries = [0.0] + scene_starts[1:] + [duration]
    durations = [b-a for a,b in zip(boundaries,boundaries[1:])]
    if any(d<=.12 for d in durations):
        raise RuntimeError('Google TTS 장면별 길이가 비정상입니다.')
    cues=[]
    for i, row in enumerate(spec['cue_specs']):
        end = starts[i+1] if i+1<len(starts) else duration
        cues.append((starts[i], end, row['text']))
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(wav_bytes)
    metrics = wav_metrics(path)
    if metrics['rms'] < 20 or metrics['active_ratio'] < .02:
        path.unlink(missing_ok=True)
        raise RuntimeError('Google 음성이 무음이거나 손상된 파일입니다.')
    return {'source': spec['source'], 'spoken': spec['source'], 'metrics': metrics,
            'engine': 'Google Cloud Neural2 / SSML_MARK', 'durations': durations,
            'cues': cues, 'voice': spec['voice'], 'alignment_mode': 'GOOGLE_SSML_MARK',
            'billable_upper_chars': spec['billable_upper_chars']}


def synthesize_google(spec, folder, *, project_id, ledger_path, month_limit_usd,
                      approved=False, cancel=None, transport=None):
    if not approved:
        raise PermissionError('Google Neural2 합성 비용을 이번 요청에 대해 승인해야 합니다.')
    if cancel is not None and cancel.is_set():
        raise InterruptedError('취소됨. Google TTS API를 호출하지 않았습니다.')
    if not re.fullmatch(r'[a-z][a-z0-9-]{3,61}[a-z0-9]', project_id.strip()):
        raise ValueError('Google 할당량 프로젝트 ID가 올바르지 않습니다.')
    rid = reserve_request(ledger_path, spec['estimated_max_usd'], month_limit_usd)
    try:
        # One call maximum; deliberately no implicit retry on ambiguous errors.
        raw = (transport or _authorized_google_request)(spec['request'], project_id, cancel=cancel)
        parsed = parse_result(raw, spec, Path(folder)/'speech_google.wav')
    except Exception:
        # Conservative charge accounting: even a failed request may have been billed.
        raise
    record_result(ledger_path, rid, 'SUCCESS')
    return Path(folder)/'speech_google.wav', parsed
