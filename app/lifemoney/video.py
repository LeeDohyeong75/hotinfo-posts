from __future__ import annotations
from pathlib import Path
import json, shutil, subprocess, time, threading
from .graphics import render_instagram, render_scene
from .core import caption
from .speech import synthesize_windows, synthesize_timed, join_wav, wav_metrics
from .graphics import font, wrap_lines, locate_font
from PIL import Image, ImageDraw
from dataclasses import dataclass


# LIFEMONEY_LOCAL_MICRO_TEMPO_V1: no additional paid calls, ≤2% local adjustment only.
def _safe_cloud_tempo(natural: float, minimum: float, maximum: float) -> float:
    """Return FFmpeg atempo factor for a tiny timing overrun; never bill Google again.

    A lower-than-minimum narration or an overrun requiring more than 2% adjustment
    is still rejected. This does NOT change source text or fake narration time.
    """
    import math
    if not all(math.isfinite(float(n)) and float(n) > 0 for n in (natural, minimum, maximum)):
        raise ValueError('음성 길이 기준값이 잘못되었습니다.')
    if minimum > maximum:
        raise ValueError('음성 길이 범위가 올바르지 않습니다.')
    if natural < minimum:
        raise RuntimeError(f'Google 음성 {natural:.2f}초가 최소 {minimum:.1f}초보다 짧습니다. 자동 무음 늘리기는 하지 않습니다.')
    if natural <= maximum:
        return 1.0
    # Guard the final FFmpeg rounding error by ending just below the hard cap.
    factor = natural / (maximum - 0.05)
    if factor > 1.02:
        raise RuntimeError(f'Google 음성 {natural:.2f}초는 미세 보정 한도 2%를 초과합니다. 원고 길이를 재검토하세요. 합성 WAV는 보존됩니다.')
    return factor


def locate_ffmpeg(project_root:Path):
    bundled=project_root/'bin'/'ffmpeg.exe'
    return str(bundled) if bundled.exists() else shutil.which('ffmpeg')


def srt_time(seconds):
    milli=int(seconds*1000)
    h,rem=divmod(milli,3600000);m,rem=divmod(rem,60000);s,ms=divmod(rem,1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


from .render_settings import STYLE


def _wrap_subtitle(text: str, limit=23):
    # Pixel-based Korean wrapping, no omitted characters or ellipses.
    d=ImageDraw.Draw(Image.new('RGB',(1080,1920)))
    lines=wrap_lines(d,text,font(STYLE.font_size),1080-STYLE.left-STYLE.right-2*STYLE.outline,10000)
    return ['\n'.join(lines[i:i+2]) for i in range(0,len(lines),2)] or ['']


def make_cues(scenes,durations):
    pos=0;result=[]
    for scene,duration in zip(scenes,durations):
        chunks=_wrap_subtitle(scene.narration)
        total=sum(len(c.replace('\n','')) for c in chunks)
        start=pos
        for i,c in enumerate(chunks):
            end=pos+duration if i==len(chunks)-1 else start+duration*len(c.replace('\n',''))/max(1,total)
            result.append((start,end,c));start=end
        pos+=duration
    return result


def create_srt(scenes,durations,path,cues=None):
    cues=make_cues(scenes,durations) if cues is None else cues
    lines=[]
    for i,(a,b,c) in enumerate(cues,1):lines += [str(i),f'{srt_time(a)} --> {srt_time(b)}',c,'']
    path.write_text('\n'.join(lines),encoding='utf-8-sig')


def create_ass(cues,path):
    family='Malgun Gothic' if __import__('os').name=='nt' else 'NanumGothic'
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{family},{STYLE.font_size},{STYLE.color},&H00FFFFFF,&H00101820,&H00101820,-1,0,0,0,100,100,0,0,1,{STYLE.outline},1,2,{STYLE.left},{STYLE.right},{STYLE.bottom},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def stamp(t):
        cs=round(t*100);h,rem=divmod(cs,360000);m,rem=divmod(rem,6000);sec,cs=divmod(rem,100)
        return f'{h}:{m:02}:{sec:02}.{cs:02}'
    for a,b,text in cues:
        # Prevent user text being interpreted as ASS commands.
        safe=text.replace('\\','／').replace('{','｛').replace('}','｝').replace('\n',r'\N')
        import re
        safe=re.sub(r'\d[\d,.]*(?:%|원|년|월|일)?',lambda m:r'{\c&H00D6EC80&}'+m.group()+r'{\c'+STYLE.color+r'&}',safe,count=1)
        header+=f'Dialogue: 0,{stamp(a)},{stamp(b)},Default,,0,0,0,,{safe}\n'
    path.write_text(header,encoding='utf-8-sig')
    from .visual_scenes import emphasize_ass
    emphasize_ass(path)


def ffconcat_quote(p:Path):
    # Paths written relative to the output directory and quoted for the concat demuxer.
    return "'" + p.name.replace("'","'\\''") + "'"


def create_concat(images, durations, path):
    lines=['ffconcat version 1.0']
    for im,d in zip(images,durations):
        lines.extend(['file '+ffconcat_quote(im),f'duration {d:.4f}'])
    lines.append('file '+ffconcat_quote(images[-1]))
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')


def probe_video(path, ffprobe='ffprobe'):
    exe=shutil.which(ffprobe)
    if exe is None:
        return {'note':'ffprobe가 없어 자동 검사 불가'}
    cmd=[exe,'-v','error','-show_entries','format=duration:stream=codec_name,width,height,codec_type,duration',
         '-of','json',str(path)]
    out=subprocess.run(cmd,capture_output=True,text=True,timeout=30,check=True)
    return json.loads(out.stdout)


def _produce(plan, output_root:Path, project_root:Path, *,
            silent_preview=False, preview_seconds=None, render_size=(1080,1920), fps=24,
            progress=None, cancel:threading.Event|None=None, target_seconds=None,
            speech_rate=0,speech_volume=100,voice_name='',tts_engine='sapi',
            google_project='',cloud_limit_usd=0,cloud_approved=False,cloud_user_dir=None,_job_started=None):
    from dataclasses import replace
    from .core import verify_structure
    import re
    status,warnings=verify_structure(plan.topic)
    if status=='BLOCK' or plan.status=='BLOCK':raise ValueError('BLOCK 콘텐츠는 제작할 수 없습니다.')
    if any(any(c in scene.narration for c in '{}\\') for scene in plan.scenes):
        raise ValueError('자막 제어문자(중괄호/역슬래시)는 원고에서 제거해 주세요.')
    source=' '.join([plan.topic.title]+plan.topic.points)
    numbers=set(re.findall(r'\d[\d,.]*',source))
    added=set(re.findall(r'\d[\d,.]*',' '.join(s.narration for s in plan.scenes)))-numbers
    if added:raise ValueError('원고에 입력 근거에 없는 숫자가 있습니다. 핵심 내용과 출처부터 확인하세요: '+', '.join(sorted(added)))
    plan=replace(plan,status=status,warnings=list(dict.fromkeys(plan.warnings+warnings)))
    quick=getattr(plan,'mode','legacy')=='quick'
    target_seconds=target_seconds if target_seconds is not None else (32 if quick else 40)
    minimum,maximum=(30,35) if quick else (40,60)
    if not minimum<=target_seconds<=maximum:raise ValueError(f'목표 길이는 {minimum}~{maximum}초로 설정하세요.')
    if tts_engine not in {'sapi','openai','google_neural2_a','google_neural2_c'}:
        raise ValueError('지원하지 않는 음성 엔진입니다.')
    if tts_engine.startswith('google') and not silent_preview and not cloud_approved:
        raise PermissionError('Google Neural2는 이번 요청의 예상 비용 승인 없이는 실행되지 않습니다.')
    def report(s):
        if progress: progress(s)
        if cancel and cancel.is_set(): raise InterruptedError('사용자가 작업을 취소했습니다.')
    ffmpeg=locate_ffmpeg(project_root)
    if not ffmpeg: raise RuntimeError('FFmpeg가 설치되지 않았습니다. README의 FFmpeg 설정을 확인해 주세요.')
    output_root=Path(output_root).resolve();output_root.mkdir(parents=True,exist_ok=True)
    from datetime import datetime
    import uuid
    work=output_root/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
    work.mkdir(parents=True)
    if _job_started:_job_started(work)
    report('주제 확인 → 원고 구성 완료')
    report('이미지 제작: 인스타그램')
    card=render_instagram(plan,work/'instagram_1080x1350.png')
    images=[]
    report('이미지 제작: 쇼츠 장면')
    for i,s in enumerate(plan.scenes):
        report(f'  장면 이미지 {i+1}/{len(plan.scenes)}')
        img=work/f'scene_{i+1:02d}.jpg'
        render_scene(plan,s,i,img,render_size)
        images.append(img)
    report('음성 제작 및 자막 준비')
    audio=None;voice_metrics=[];alignment_mode='SIMULATED';speech_info={}
    from .timing import full_script,align,preview_durations
    if silent_preview:
        total=float(preview_seconds or target_seconds)
        if quick:durations=preview_durations(plan.scenes,total)
        else:
            intro=min(5,total/len(images));durations=[intro]+[(total-intro)/(len(images)-1)]*(len(images)-1)
        cues=make_cues(plan.scenes,durations)
    else:
        audio_folder=work/'audio';audio_folder.mkdir()
        text,_=full_script(plan.scenes)
        if tts_engine.startswith('google'):
            from .cloud_tts import build_request, synthesize_google, ledger_file
            cloud_voice = 'ko-KR-Neural2-A' if tts_engine == 'google_neural2_a' else 'ko-KR-Neural2-C'
            # Cloud TTS rate is independent from SAPI's integer Rate. Default to 1.0.
            cloud_rate = max(.8, min(1.2, 1.0 + speech_rate * .04))
            spec = build_request(plan.scenes, _wrap_subtitle, voice=cloud_voice, speaking_rate=cloud_rate)
            if cancel and cancel.is_set():raise InterruptedError('제작 취소. 유료 API는 사용하지 않았습니다.')
            report(f"Google Neural2 요청: 1회 / 최악 과금 상한 ${spec['estimated_max_usd']}")
            raw_audio,payload=synthesize_google(spec,audio_folder,project_id=google_project,
                ledger_path=ledger_file(Path(cloud_user_dir) if cloud_user_dir else output_root.parent),
                month_limit_usd=cloud_limit_usd,approved=cloud_approved,cancel=cancel)
            natural=payload['metrics']['duration']
            # Consent and budget checks have already passed; do not call TTS again.
            # A <=2% pitch-preserving local atempo correction avoids repeat billing.
            factor=_safe_cloud_tempo(natural,minimum,maximum)
            if factor!=1.0:
                report(f'Google 음성 {natural:.2f}초: 로컬에서 {factor:.4f}배 미세 보정 (추가 API 호출 없음)')
        elif tts_engine=='openai':
            from .openai_tts import synthesize_openai_scenes
            report('OpenAI 음성 요청: 장면별 1회')
            raw_audio,payload=synthesize_openai_scenes(plan.scenes,audio_folder,_wrap_subtitle,ffmpeg,Path(project_root),cancel=cancel)
            natural=payload['metrics']['duration']
            factor=1.0 if minimum<=natural<=maximum else natural/target_seconds
            if not .90<=factor<=1.10:
                raise RuntimeError(f'현재 음성은 {natural:.1f}초입니다. 자연스러움을 위해 자동 속도 보정은 ±10%로 제한합니다. 원고 또는 음성 속도를 조정해 {minimum}~{maximum}초에 맞춰 주세요.')
        else:
            raw_audio,payload=synthesize_timed(text,audio_folder,rate=speech_rate,volume=100,voice=voice_name,cancel=cancel)
            natural=payload['metrics']['duration']
            # Preserve the existing SAPI speed handling unchanged.
            factor=1.0 if minimum<=natural<=maximum else natural/target_seconds
            if not .90<=factor<=1.10:
                raise RuntimeError(f'현재 음성은 {natural:.1f}초입니다. 자연스러움을 위해 자동 속도 보정은 ±10%로 제한합니다. 원고 또는 음성 속도를 조정해 {minimum}~{maximum}초에 맞춰 주세요.')
        if not 1<=speech_volume<=100:raise ValueError('음량은 1~100으로 설정하세요.')
        audio=work/'narration.wav'
        filters=[f'atempo={factor:.9f}'] if factor!=1.0 else []
        filters+=['loudnorm=I=-16:TP=-1.5:LRA=7',f'volume={speech_volume/100}']
        audio_cmd=[ffmpeg,'-v','error','-y','-i',str(raw_audio),'-af',','.join(filters),
                   '-ar','24000','-ac','1','-c:a','pcm_s16le',str(audio)]
        run_process(audio_cmd,work,cancel)
        if tts_engine.startswith('google') or tts_engine=='openai':
            # SSML marks are genuine Google-provided timings. Rescale each mark by
            # exactly the local audio tempo factor; no invented subtitle events.
            durations=[d/factor for d in payload['durations']]
            cues=[(a/factor,b/factor,line) for a,b,line in payload['cues']]
        else:
            durations,cues=align(plan.scenes,payload,factor,_wrap_subtitle)
        processed=wav_metrics(audio);delta=processed['duration']-sum(durations)
        if abs(delta)>.2:raise RuntimeError('음성 처리 후 길이 변화가 커서 동기화를 중단했습니다.')
        durations[-1]+=delta
        if cues and abs(delta)>0.0001 and (tts_engine.startswith('google') or tts_engine=='openai'):
            a,b,line=cues[-1]
            if b+delta-a<.12:
                raise RuntimeError('음성 미세 보정 후 마지막 자막 길이가 부족합니다.')
            cues[-1]=(a,b+delta,line)
        if not minimum-.05<=sum(durations)<=maximum+.05:raise RuntimeError('최종 음성 길이가 선택 모드 범위를 벗어났습니다.')
        voice_metrics=[payload['metrics'],processed]
        alignment_mode='GOOGLE_SSML_MARK' if tts_engine.startswith('google') else ('OPENAI_SCENE_TIMING' if tts_engine=='openai' else 'SAPI_WORD_EVENTS')
        speech_info={'original_seconds':natural,'tempo_factor':factor,'normalization':'loudnorm -16 LUFS target / peak -1.5dB then volume',
                     'source':text,'spoken':payload['spoken'],'engine':payload['engine'],
                     'voice':payload.get('voice',''), 'tts_engine':tts_engine}
    if not 0<sum(durations)<=120:raise RuntimeError('영상 길이가 허용 범위를 벗어났습니다.')
    create_srt(plan.scenes,durations,work/'subtitles.srt',cues)
    create_ass(cues,work/'subtitles.ass')
    (work/'timeline.json').write_text(json.dumps({'durations':durations,'cues':cues,'voice_metrics':voice_metrics,'alignment_mode':alignment_mode,'speech_info':speech_info},ensure_ascii=False,indent=2),encoding='utf-8')
    create_concat(images,durations,work/'images.ffconcat')
    (work/'instagram_caption.txt').write_text(caption(plan),encoding='utf-8-sig')
    (work/'youtube_description.txt').write_text(
        plan.topic.title+'\n\n'+caption(plan)+'\n\n#Shorts',encoding='utf-8-sig')
    (work/'plan.json').write_text(json.dumps(plan.to_dict(),ensure_ascii=False,indent=2),encoding='utf-8')
    report('영상 합성: 자막·화면 전환·오디오')
    target=work/f'youtube_shorts_{render_size[0]}x{render_size[1]}.mp4'
    cmd=[ffmpeg,'-hide_banner','-nostdin','-loglevel','error','-y',
         '-safe','0','-f','concat','-i','images.ffconcat']
    if audio:
        cmd += ['-i',audio.name]
    else:
        cmd += ['-f','lavfi','-i','anullsrc=r=44100:cl=mono']
    # Slight camera motion applies to cards only, subtitles remain stationary.
    subtitle_filter=f"fps={fps},zoompan=z='1.01+0.008*sin(on/120)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={render_size[0]}x{render_size[1]}:fps={fps}"
    pos=0
    for duration in durations:
        # Only fade in after a boundary; enable prevents later fades blanking earlier scenes.
        subtitle_filter+=f",fade=t=in:st={pos:.3f}:d=0.12:enable='between(t,{pos:.3f},{pos+.12:.3f})'"
        pos+=duration
    subtitle_filter+=",ass=subtitles.ass"
    cmd += ['-vf',subtitle_filter,
            '-c:v','libx264','-preset','veryfast','-crf','26','-pix_fmt','yuv420p',
            '-r',str(fps),'-c:a','aac','-b:a','96k','-t',f'{sum(durations):.3f}',
            '-movflags','+faststart',str(target)]
    run_process(cmd,work,cancel)
    report('품질 검사: 규격·자막·음성')
    from PIL import Image
    with Image.open(card) as check:
        assert check.size==(1080,1350)
    if not target.exists() or target.stat().st_size<1000:
        raise RuntimeError('생성된 쇼츠 파일이 올바르지 않습니다.')
    probe_exe=project_root/'bin'/'ffprobe.exe'
    probe=probe_video(target,str(probe_exe) if probe_exe.exists() else 'ffprobe')
    streams=probe.get('streams',[])
    if streams and not any(x.get('codec_type')=='video' and x.get('width')==render_size[0]
                           and x.get('height')==render_size[1] and x.get('codec_name')=='h264'
                           for x in streams):
        raise RuntimeError('생성된 MP4 해상도 또는 영상 코덱 검사에 실패했습니다.')
    meta={'file':str(target),'instagram':str(card),'duration_target':sum(durations),
          'silent_preview':silent_preview,'srt':str(work/'subtitles.srt'),
          'validation':plan.status,'video_probe':probe,'voice_metrics':voice_metrics,'mode':plan.mode,
          'publish_ready':False,'review_state':'DEMO' if plan.topic.demo else 'REVIEW_REQUIRED',
          'alignment_mode':alignment_mode,'speech_info':speech_info}
    from .quality import inspect_output
    quality=inspect_output(work,render_size,len(images),silent_preview,probe,cues,sum(durations),cancel=cancel)
    meta['quality']=quality
    (work/'quality_report.json').write_text(json.dumps(quality,ensure_ascii=False,indent=2),encoding='utf-8')
    if any(q['status']=='FAIL' for q in quality):raise RuntimeError('품질 검사 실패. quality_report.json을 확인하세요.')
    (work/'result.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    report('시연용 저장 완료: '+str(work) if plan.topic.demo else '검토용 저장 완료: '+str(work))
    return work


def run_process(cmd,work,cancel=None):
    with (work/'ffmpeg_error.log').open('wb') as err:
        process=subprocess.Popen(cmd,cwd=str(work),stdout=subprocess.DEVNULL,stderr=err)
        start=time.monotonic()
        try:
            while process.poll() is None:
                if cancel and cancel.is_set():raise InterruptedError('영상/음성 합성을 중단했습니다.')
                if time.monotonic()-start>900:raise RuntimeError('합성 시간 초과 (15분).')
                time.sleep(.1)
        finally:
            if process.poll() is None:process.kill();process.wait()
    if process.returncode:
        raise RuntimeError('FFmpeg 실패: '+(work/'ffmpeg_error.log').read_text(encoding='utf-8',errors='replace')[-1800:])


def produce(plan,output_root,project_root,**options):
    """Persist crash/retry diagnostics separately from the unchanged jobs database."""
    from datetime import datetime,timezone
    import os
    work=None
    def record(state,error=''):
        if work is None:return
        target=work/'job_state.json';temp=work/'job_state.tmp'
        temp.write_text(json.dumps({'state':state,'error':error,'pid':os.getpid(),
            'updated_at':datetime.now(timezone.utc).isoformat()},ensure_ascii=False,indent=2),encoding='utf-8')
        temp.replace(target)
    def started(folder):
        nonlocal work
        work=folder;record('RUNNING')
    try:
        result=_produce(plan,output_root,project_root,_job_started=started,**options)
        # LIFEMONEY_AUTO_OFFLINE_REVIEW_V1: read-only report, no API, no publish.
        from .auto_review_hook import run_review
        run_review(result, project_root, options.get('progress'))
        record('REVIEW_REQUIRED' if not plan.topic.demo else 'DEMO')
        return result
    except InterruptedError as e:
        record('CANCELLED',str(e));raise
    except Exception as e:
        record('FAILED',str(e));raise
