"""OpenAI 음성 합성(선택 사항, 사용자가 키 파일을 직접 넣은 경우에만 사용).
- 키: 프로그램 폴더의 openai_key.txt (첫 줄) 또는 환경변수 OPENAI_API_KEY. 키는 화면·로그에 쓰지 않습니다.
- 장면(문장)마다 1회 요청합니다. 요청 글자 수는 openai_usage.log 에 기록합니다.
- 접속 대상은 api.openai.com 하나뿐입니다."""
from __future__ import annotations
import json, os, subprocess, tempfile, time, wave, urllib.request, urllib.error
from datetime import datetime
from pathlib import Path

ENDPOINT='https://api.openai.com/v1/audio/speech'
MODEL='gpt-4o-mini-tts'
VOICE='nova'
INSTRUCTIONS=('당신은 한국 방송사의 신뢰감 있는 뉴스 앵커입니다. 표준 서울말로 또렷하고 안정적인 발음을 쓰고, '
              '문장 끝은 단정하게 내리며 과장된 억양이나 들뜬 감탄은 피하세요. 쇼츠에 맞게 약간 빠르지만 명확한 속도로 읽고, '
              '숫자와 날짜, 금액은 천천히 또박또박 읽으세요.')
KIND_EXTRA={'hook':' 첫 문장은 시선을 끄는 힘 있고 긴장감 있는 목소리로 시작하세요.',
            'warn':' 중요한 주의사항이므로 차분하지만 무게감 있게 읽으세요.',
            'cta':' 마무리는 친근하고 따뜻한 톤으로 읽으세요.'}
GAP=0.18
DEFAULT_SPEED=1.12      # 1.0 = 원래 속도. 프로그램 폴더의 '음성속도.txt' 에 숫자를 적으면 바뀝니다(0.8~1.5).
_SPEED=[DEFAULT_SPEED]

def read_speed(base:Path)->float:
    for d in (Path(base),Path(base).parent,Path(base).parent.parent):
        f=Path(d)/'음성속도.txt'
        if f.is_file():
            try:
                v=float(f.read_text(encoding='utf-8-sig').strip().split()[0])
                return min(1.5,max(0.8,v))
            except Exception:pass
    return DEFAULT_SPEED

def find_key(base:Path)->str:
    k=os.environ.get('OPENAI_API_KEY','').strip()
    if k:return k
    for d in (base, base.parent, base.parent.parent):
        f=Path(d)/'openai_key.txt'
        if f.is_file():
            for line in f.read_text(encoding='utf-8-sig').splitlines():
                line=line.strip()
                if line and not line.startswith('#'):return line
    return ''

def current_voice(base:Path)->str:
    for d in (Path(base),Path(base).parent,Path(base).parent.parent):
        f=Path(d)/'openai_voice.txt'
        if f.is_file():
            v=f.read_text(encoding='utf-8-sig').strip().splitlines()
            if v and v[0].strip():return v[0].strip()
    return VOICE

_VOICE_NOW=[VOICE]
def _request_audio(key:str, text:str, extra:str='')->bytes:
    body=json.dumps({'model':MODEL,'voice':_VOICE_NOW[0],'input':text,'instructions':INSTRUCTIONS+extra,'response_format':'mp3'}).encode('utf-8')
    req=urllib.request.Request(ENDPOINT,data=body,method='POST',
        headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=90) as r:return r.read()
    except urllib.error.HTTPError as e:
        detail=''
        try:detail=json.loads(e.read().decode('utf-8','replace')).get('error',{}).get('message','')
        except Exception:pass
        raise RuntimeError(f'OpenAI 음성 요청 실패(HTTP {e.code}): {detail[:200]}') from None
    except urllib.error.URLError as e:
        raise RuntimeError('OpenAI에 연결하지 못했습니다. 인터넷 연결을 확인하세요: '+str(e.reason)[:120]) from None

def _to_wav(ffmpeg:str, mp3:Path, wav:Path):
    cmd=[ffmpeg,'-v','error','-y','-i',str(mp3)]
    if abs(_SPEED[0]-1.0)>0.01:cmd+=['-filter:a','atempo=%.3f'%_SPEED[0]]     # 높낮이는 그대로, 빠르기만 조절
    p=subprocess.run(cmd+['-ar','24000','-ac','1','-c:a','pcm_s16le',str(wav)],capture_output=True)
    if p.returncode or not wav.exists():
        raise RuntimeError('받은 음성을 변환하지 못했습니다.')

def _wav_info(path:Path):
    with wave.open(str(path),'rb') as w:
        return w.getnchannels(),w.getsampwidth(),w.getframerate(),w.readframes(w.getnframes())

def synthesize_openai_scenes(scenes, folder:Path, wrap, ffmpeg:str, key_base:Path, cancel=None):
    """장면별로 음성을 만들고 이어 붙입니다. 반환: (wav 경로, payload)."""
    key=find_key(key_base)
    if not key:raise RuntimeError('OpenAI 키가 없습니다(openai_key.txt).')
    _SPEED[0]=read_speed(key_base)
    folder.mkdir(parents=True,exist_ok=True)
    pcm=[];durations=[];cues=[];t=0.0;spoken=[];total_chars=0
    fmt=None
    for i,scene in enumerate(scenes):
        if cancel and cancel.is_set():raise InterruptedError('음성 제작을 취소했습니다.')
        text=' '.join(scene.narration.split())
        total_chars+=len(text)
        mp3=folder/f'scene_{i:02d}.mp3';wav=folder/f'scene_{i:02d}.wav'
        mp3.write_bytes(_request_audio(key,text))
        _to_wav(ffmpeg,mp3,wav)
        ch,width,rate,data=_wav_info(wav)
        if fmt is None:fmt=(ch,width,rate)
        dur=len(data)/(ch*width*rate)
        if dur<0.3:raise RuntimeError('받은 음성이 너무 짧습니다: 장면 %d'%(i+1))
        chunks=wrap(text) or [text]
        weights=[max(1,len(''.join(c.split()))) for c in chunks]
        s=sum(weights);pos=t
        for c,wt in zip(chunks,weights):
            span=dur*wt/s;cues.append((pos,pos+span,c));pos+=span
        pcm.append(data+b'\x00'*int(round(GAP*rate))*ch*width)
        durations.append(dur+GAP);t+=dur+GAP;spoken.append(text)
    out=folder/'openai_joined.wav'
    with wave.open(str(out),'wb') as w:
        w.setnchannels(fmt[0]);w.setsampwidth(fmt[1]);w.setframerate(fmt[2])
        for d in pcm:w.writeframes(d)
    try:
        with open(Path(key_base)/'openai_usage.log','a',encoding='utf-8') as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\tmodel={MODEL}\tscenes={len(scenes)}\tchars={total_chars}\n")
    except Exception:pass
    payload={'metrics':{'duration':t},'durations':durations,'cues':cues,
             'spoken':' '.join(spoken),'engine':'openai:'+MODEL,'voice':VOICE}
    return out,payload


def synth_scene_files(spoken, kinds, folder:Path, ffmpeg:str, key_base:Path, voice:str|None=None):
    """장면별 읽을 글(spoken 목록)을 wav 파일 목록으로 만듭니다."""
    key=find_key(key_base)
    if not key:raise RuntimeError('OpenAI 키가 없습니다(openai_key.txt).')
    _VOICE_NOW[0]=voice or current_voice(key_base)
    _SPEED[0]=read_speed(key_base)
    folder.mkdir(parents=True,exist_ok=True);files=[];chars=0
    for i,(text,kind) in enumerate(zip(spoken,kinds)):
        mp3=folder/f'scene_{i:02d}.mp3';wav=folder/f'scene_{i:02d}.wav'
        mp3.write_bytes(_request_audio(key,text,KIND_EXTRA.get(kind,'')))
        _to_wav(ffmpeg,mp3,wav);chars+=len(text)
        with wave.open(str(wav),'rb') as w:
            if w.getnframes()/w.getframerate()<0.3:raise RuntimeError('받은 음성이 너무 짧습니다: 장면 %d'%(i+1))
        files.append(wav)
    try:
        with open(Path(key_base)/'openai_usage.log','a',encoding='utf-8') as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\tmodel={MODEL}\tvoice={_VOICE_NOW[0]}\tscenes={len(spoken)}\tchars={chars}\n")
    except Exception:pass
    return files
