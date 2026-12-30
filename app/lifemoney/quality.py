"""Measured checks only; visual/semantic and pronunciation review stay WARN."""
from pathlib import Path
from PIL import Image,ImageStat,ImageDraw
import re

def inspect_output(work,size,scene_count,silent,probe,cues,total,cancel=None):
    results=[]
    def add(name,ok,detail=''):
        results.append({'check':name,'status':'PASS' if ok else 'FAIL','detail':detail})
    with Image.open(work/'instagram_1080x1350.png') as im:
        add('인스타그램 규격',im.size==(1080,1350))
    scenes=sorted(work.glob('scene_*.jpg'))
    add('장면 이미지 수',len(scenes)==scene_count,str(len(scenes)))
    for p in scenes:
        with Image.open(p) as im:
            add(p.name+' 규격/빈 화면',im.size==tuple(size) and max(ImageStat.Stat(im).stddev)>8)
    add('자막 1~2줄',bool(cues) and all(1<=len(c.splitlines())<=2 for _,_,c in cues))
    add('자막 시간 순서',all(0<=a<b<=total+.02 for a,b,_ in cues) and all(cues[i][1]<=cues[i+1][0]+.02 for i in range(len(cues)-1)))
    import json
    plan=json.loads((work/'plan.json').read_text(encoding='utf-8'))
    actual=''.join(''.join(c.split()) for _,_,c in cues)
    expected=''.join(''.join(s['narration'].split()) for s in plan['scenes'])
    add('자막 원고 일치 (공백 제외)',actual==expected)
    from .video import STYLE
    from .graphics import font,width
    draw=ImageDraw.Draw(Image.new('RGB',(1080,1920)))
    add('자막 가로 안전영역',all(width(draw,line,font(STYLE.font_size))<=1080-STYLE.left-STYLE.right for _,_,c in cues for line in c.splitlines()))
    streams=probe.get('streams',[])
    if streams:
        add('H.264/9:16/해상도',any(s.get('codec_name')=='h264' and (s.get('width'),s.get('height'))==tuple(size) for s in streams) and size[0]*16==size[1]*9)
        add('AAC 오디오 스트림',any(s.get('codec_name')=='aac' for s in streams))
        audio=[s for s in streams if s.get('codec_type')=='audio']
        if audio and audio[0].get('duration'):
            add('영상·오디오 스트림 길이',abs(float(audio[0]['duration'])-total)<.25)
        add('영상 길이',abs(float(probe['format']['duration'])-total)<.25)
    else:results.append({'check':'ffprobe 검사','status':'WARN','detail':'ffprobe 미설치. 자동 규격 확인 불가'})
    # Decode one actual frame per scene. This is not OCR or a full aesthetic review.
    import subprocess,hashlib
    from .video import locate_ffmpeg
    exe=locate_ffmpeg(Path(__file__).resolve().parents[1])
    timeline=json.loads((work/'timeline.json').read_text(encoding='utf-8'))
    if plan.get('mode')=='quick':
        add('B형 30~35초',30-.05<=total<=35+.05)
        results.append({'check':'B형 7~10장면','status':'PASS' if 7<=scene_count<=10 else 'WARN','detail':'정보가 짧으면 의미 없는 장면을 추가하지 않음'})
        add('10초 이내 첫 실용 정보',timeline['durations'][0]<10)
        long=[round(x,2) for x in timeline['durations'] if not 2<=x<=4.5]
        results.append({'check':'약 2~4초 화면 변화','status':'WARN' if long else 'PASS','detail':str(long) if long else '전 장면 2~4.5초'})
    results.append({'check':'실제 발화 타이밍','status':'WARN' if silent else 'PASS',
                    'detail':'무음 시뮬레이션: 글자 비중 기반' if silent else '실제 발화 시점 기반: '+timeline.get('alignment_mode','UNKNOWN')+'; 청취 정합성 별도 검수'})
    video=next(work.glob('youtube_shorts_*.mp4'));pos=0;hashes=[]
    for i,duration in enumerate(timeline['durations']):
        if cancel and cancel.is_set():raise InterruptedError('품질 검사를 중단했습니다.')
        command=[exe,'-v','error','-ss',str(pos+duration/2),'-i',str(video),'-frames:v','1','-vf','scale=180:320','-f','rawvideo','-pix_fmt','rgb24','-']
        decoded=subprocess.run(command,capture_output=True,timeout=25)
        raw=decoded.stdout
        good=len(raw)==180*320*3
        if good:
            frame=Image.frombytes('RGB',(180,320),raw);stats=ImageStat.Stat(frame)
            good=max(stats.mean)>10 and max(stats.stddev)>8
            hashes.append(hashlib.sha256(raw).hexdigest())
        add(f'실제 영상 장면 {i+1} 중간 프레임/비검정',good)
        pos+=duration
    add('장면별 화면 변화',len(set(hashes))==scene_count)
    if silent:results.append({'check':'한국어 실제 음성','status':'WARN','detail':'무음 테스트 모드. 음성 성공 아님'})
    else:
        from .speech import wav_metrics
        m=wav_metrics(work/'narration.wav')
        add('실제 비무음 PCM/길이',m['rms']>=20 and abs(m['duration']-total)<.25,str(m))
    results.append({'check':'모바일 UI 간섭·최종 프레임·발음·내용 사실성','status':'WARN','detail':'실제 휴대폰/Windows 청취 및 사용자 검토 필요. 자동 OCR/ASR 검증 아님'})
    return results
