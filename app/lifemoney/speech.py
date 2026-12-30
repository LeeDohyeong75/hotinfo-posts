"""Windows built-in Korean TTS (SAPI), without paid services.
A Korean Windows desktop voice is required; failure is explicit, never disguised as speech.
"""
from pathlib import Path
import json
import subprocess
import wave
import os
import time
import math
import struct

SCRIPT = r'''
param([Parameter(Mandatory=$true)][string]$InputPath,[Parameter(Mandatory=$true)][string]$OutputPath, [int]$Rate=0, [int]$Volume=100, [string]$Voice="")
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$items = Get-Content -LiteralPath $InputPath -Raw -Encoding UTF8 | ConvertFrom-Json
Add-Type -ReferencedAssemblies ([System.Speech.Synthesis.SpeechSynthesizer].Assembly.Location) -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Speech.Synthesis;
public class LmTiming {
    public int offset; public int length; public double time;
}
public class LmCapture {
    public static LmTiming[] Speak(SpeechSynthesizer synth, string text) {
        var events = new List<LmTiming>();
        EventHandler<SpeakProgressEventArgs> handler = (sender, e) => {
            lock(events) { events.Add(new LmTiming { offset=e.CharacterPosition, length=e.CharacterCount, time=e.AudioPosition.TotalSeconds }); }
        };
        synth.SpeakProgress += handler;
        try { synth.Speak(text); }
        finally { synth.SpeakProgress -= handler; }
        lock(events) { return events.ToArray(); }
    }
}
'@
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$found = @($synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'ko*' })
if ($found.Count -lt 1) { throw '한국어 데스크톱 TTS 음성이 없습니다. Windows 음성 언어팩/데스크톱 음성을 설치하거나 무음 미리보기를 선택하세요.' }
if ($Voice) {
  if (-not ($found | Where-Object { $_.VoiceInfo.Name -eq $Voice })) { throw '지정한 한국어 SAPI 음성을 찾을 수 없습니다.' }
  $synth.SelectVoice($Voice)
} else { $synth.SelectVoice($found[0].VoiceInfo.Name) }
$synth.Rate=$Rate
$synth.Volume=$Volume
# Explicit output format avoids the implicit 22050 Hz WAV / SAPI event clock mismatch.
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo -ArgumentList @(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
@{ patch='v0.1.2-hotfix1'; voice=$synth.Voice.Name; output_sample_rate=16000; bits=16; channels=1; rate=$Rate } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $OutputPath 'tts_engine.json') -Encoding UTF8
for ($i=0; $i -lt $items.Count; $i++) {
  $path = Join-Path $OutputPath ('speech_' + $i + '.wav')
  $synth.SetOutputToWaveFile($path, $format)
  $events = [LmCapture]::Speak($synth, [string]$items[$i])
  $jsonPath = Join-Path $OutputPath ('speech_' + $i + '.timing.json')
  ConvertTo-Json -InputObject @($events) -Depth 4 | Set-Content -LiteralPath $jsonPath -Encoding UTF8
  $synth.SetOutputToNull()
}
$synth.Dispose()
'''

def wav_metrics(path):
    with wave.open(str(path),'rb') as w:
        channels,width,rate,frames=w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes()
        raw=w.readframes(frames)
    if width!=2:raise RuntimeError('음성 검사에는 16비트 PCM WAV가 필요합니다.')
    values=struct.unpack('<'+'h'*(len(raw)//2),raw)
    rms=math.sqrt(sum(v*v for v in values)/max(1,len(values)))
    step=max(1,int(rate*channels*.02))
    active=[i for i in range(0,len(values),step) if max((abs(v) for v in values[i:i+step]),default=0)>200]
    return {'sample_rate':rate,'channels':channels,'sample_width':width,'duration':frames/rate,'rms':rms,'active_start':active[0]/(rate*channels) if active else 0,
            'active_end':min(frames/rate,(active[-1]+step)/(rate*channels)) if active else 0,
            'active_ratio':len(active)/max(1,math.ceil(len(values)/step))}


def synthesize_windows(narrations:list[str], folder:Path, *, rate=0,volume=100,voice='',cancel=None):
    if os.name != 'nt':
        raise RuntimeError('Windows SAPI 음성 합성은 Windows PC에서만 실행됩니다. 무음 테스트를 이용하세요.')
    if not -10<=rate<=10 or not 1<=volume<=100:raise ValueError('음성 속도/음량 범위가 올바르지 않습니다.')
    folder.mkdir(parents=True,exist_ok=True)
    ps1=folder/'tts.ps1';inp=folder/'tts_input.json'
    ps1.write_text(SCRIPT,encoding='utf-8-sig')
    inp.write_text(json.dumps(narrations,ensure_ascii=False),encoding='utf-8-sig')
    cmd=['powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
         '-File',str(ps1),'-InputPath',str(inp),'-OutputPath',str(folder),'-Rate',str(rate),'-Volume',str(volume)]
    if voice:cmd+=['-Voice',voice]
    # File-backed stderr avoids a full pipe blocking cancellation.
    with (folder/'tts_stdout.log').open('wb') as out,(folder/'tts_error.log').open('wb') as err:
        process=subprocess.Popen(cmd,stdout=out,stderr=err)
        start=time.monotonic()
        try:
            while process.poll() is None:
                if cancel and cancel.is_set():raise InterruptedError('음성 제작을 취소했습니다.')
                if time.monotonic()-start>240:raise RuntimeError('음성 제작 시간 초과 (240초).')
                time.sleep(.1)
        finally:
            if process.poll() is None:process.kill();process.wait()
    if process.returncode:
        raise RuntimeError('Windows 한국어 음성 생성 실패. 한국어 데스크톱 SAPI 음성을 설치하거나 무음 테스트를 선택하세요. 상세: '+
                           (folder/'tts_error.log').read_bytes().decode('utf-8',errors='replace')[-800:])
    files=[folder/f'speech_{i}.wav' for i in range(len(narrations))]
    for f in files:
        if not f.exists():raise RuntimeError('음성 파일 누락: '+f.name)
        m=wav_metrics(f)
        if m['duration']<.1 or m['rms']<20 or m['active_ratio']<.02:
            raise RuntimeError('음성이 없거나 거의 무음입니다: '+f.name)
    return files


def join_wav(files:list[Path], dst:Path, gap=0.22, min_seconds=8.0):
    fmt=None
    pieces=[]; durations=[]
    for p in files:
        with wave.open(str(p),'rb') as w:
            meta=(w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())
            if fmt is not None and meta != fmt:
                raise RuntimeError('장면별 WAV 파일 오디오 형식이 다릅니다.')
            fmt=meta
            data=w.readframes(w.getnframes())
            duration=w.getnframes()/w.getframerate()
        target_duration=max(duration+gap,min_seconds)
        durations.append(target_duration)
        extra_silence=int(round((target_duration-duration)*meta[2]))*meta[0]*meta[1]
        pieces.append((data,extra_silence))
    if fmt is None:
        raise ValueError('합성된 음성이 없습니다.')
    nchannels,sampwidth,rate,comptype=fmt
    with wave.open(str(dst),'wb') as output:
        output.setnchannels(nchannels);output.setsampwidth(sampwidth)
        output.setframerate(rate)
        for data,zero_count in pieces:
            output.writeframes(data);output.writeframes(b'\x00'*zero_count)
    return durations


def synthesize_timed(text,folder,**kwargs):
    from .pronunciation import normalize
    try:spoken,mapping=normalize(text)
    except ValueError as e:raise RuntimeError('숫자·날짜 읽기 변환 실패. 입력값을 확인하세요: '+str(e)) from e
    files=synthesize_windows([spoken],folder,**kwargs)
    timing_file=folder/'speech_0.timing.json'
    if not timing_file.exists():raise RuntimeError('음성 엔진의 발화 시점 파일이 없습니다. 무음 테스트로 전환하고 음성을 점검하세요.')
    events=json.loads(timing_file.read_text(encoding='utf-8-sig'))
    if isinstance(events,dict):events=[events]
    if not events:raise RuntimeError('한국어 음성 엔진이 발화 시점을 제공하지 않았습니다. 정확한 자막 동기화 불가.')
    # System.Speech offsets count UTF-16 code units; convert to Python characters.
    utf16=[]
    for i,ch in enumerate(spoken):utf16.extend([i]*(len(ch.encode('utf-16-le'))//2))
    mapped=[]
    for event in events:
        start=int(event['offset']);end=start+int(event['length'])
        if start<0 or end>len(utf16) or end<=start:raise RuntimeError('음성 엔진 문자 위치가 원고와 맞지 않습니다.')
        spans=mapping[utf16[start]:utf16[end-1]+1]
        mapped.append({'start':min(x[0] for x in spans),'end':max(x[1] for x in spans),'time':float(event['time'])})
    covered=set()
    for e in mapped:covered.update(range(e['start'],e['end']))
    needed={i for i,c in enumerate(text) if c.isalnum()}
    if not needed or len(needed & covered)/len(needed)<.9:
        raise RuntimeError('발화 시점 정보가 원고를 충분히 포함하지 않습니다. 음성 엔진을 확인하세요.')
    metrics=wav_metrics(files[0])
    diagnostic={'patch':'v0.1.2-hotfix1','metrics':metrics,'event_count':len(mapped),
                'first_event_seconds':mapped[0]['time'],'last_event_seconds':mapped[-1]['time']}
    (folder/'timing_diagnostic.json').write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2),encoding='utf-8')
    if any(not math.isfinite(e['time']) or e['time']<0 or e['time']>metrics['duration'] for e in mapped):
        raise RuntimeError('음성 엔진의 시간 정보가 WAV 범위를 벗어났습니다. '
                           f"WAV={metrics['duration']:.3f}초, 마지막 발화={mapped[-1]['time']:.3f}초. timing_diagnostic.json을 확인하세요.")
    if any(b['time']<a['time'] or b['start']<a['start'] for a,b in zip(mapped,mapped[1:])):
        raise RuntimeError('음성 엔진의 발화 순서 정보가 올바르지 않습니다.')
    payload={'source':text,'spoken':spoken,'events':mapped,'metrics':metrics,'engine':'Windows SAPI - SpeakProgress'}
    (folder/'speech_alignment.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    return files[0],payload
