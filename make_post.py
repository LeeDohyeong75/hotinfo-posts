"""핫정보 체크 · 카드뉴스+쇼츠 만들기
주제\\*.json 을 읽어 결과\\날짜_이름\\ 에 카드 5장, 쇼츠 영상, 인스타 캡션, 유튜브 설명을 만듭니다.
네트워크·유료 서비스·자동 게시 없음."""
import sys,os,json,re,shutil,traceback
from pathlib import Path
from datetime import datetime,timezone
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'app'))
if os.name!='nt':   # Windows 는 맑은 고딕을 자동으로 씁니다
    def lf(bold=False): return '/usr/share/fonts/opentype/noto/NotoSansCJK-%s.ttc'%('Bold' if bold else 'Regular')
import lifemoney.evidence_studio as es, lifemoney.video
if os.name!='nt':
    for m in list(sys.modules.values()):
        if m and getattr(m,'__name__','').startswith('lifemoney') and hasattr(m,'locate_font'): m.locate_font=lf
from lifemoney.brief_builder import build_pack_from_brief
from lifemoney.core import Topic,Scene,Plan
from lifemoney.video import produce, locate_ffmpeg
from lifemoney import shorts_v2
from lifemoney.ko_speak import speak as ko_speak
from lifemoney.openai_tts import find_key, current_voice, synth_scene_files, _request_audio
import lifemoney.openai_tts as _otts

VOICE = '--silent' not in sys.argv


def build_shorts_v2(brief, out:Path, tmp:Path):
    scenes=brief['shorts']
    spoken=[ko_speak(s.get('say') or s['speak']) for s in scenes]
    kinds=[s['kind'] for s in scenes]
    ffmpeg=locate_ffmpeg(HERE/'app')
    if not ffmpeg: raise RuntimeError('FFmpeg를 찾지 못했습니다.')
    files=None; voiced=''
    if VOICE:
        engines=(['openai'] if find_key(HERE) else [])+['sapi']
        for e in engines:
            try:
                if e=='openai': files=synth_scene_files(spoken,kinds,tmp/'tts_openai',ffmpeg,HERE)
                else:
                    from lifemoney.speech import synthesize_windows
                    files=synthesize_windows(spoken,tmp/'tts_sapi',rate=0)
                voiced=e; break
            except Exception as ex:
                print(f'  ({e} 음성 실패):',str(ex)[:160])
        if files is None: print('  (음성을 만들지 못해 자막만 있는 영상으로 만듭니다)')
    total=shorts_v2.build(scenes,files,out/'쇼츠영상.mp4',tmp/'v2',ffmpeg)
    print(f'  영상 길이 약 {total:.0f}초, 장면 {len(scenes)}개')
    if total>175: print('  [주의] 쇼츠 최대 길이(3분)에 가깝습니다. 대본을 줄이세요.')
    return voiced

def build_one(path:Path, out:Path):
    brief=json.load(open(path,encoding='utf8'))
    out.mkdir(parents=True,exist_ok=True)
    for _m in ('youtube.json','cloud.json','coupang.json','threads.json'):   # 같은 폴더 이름에 새 글을 만들면 옛 업로드 표시는 무효
        try: (out/_m).unlink()
        except FileNotFoundError: pass
    tmp=HERE/'_tmp'; shutil.rmtree(tmp,ignore_errors=True)
    pack=build_pack_from_brief(brief)      # 구조 검사용(통과하지 못하면 여기서 멈춥니다)
    try:
        from lifemoney import cards_v2, illustrate
        ill={}
        if '--noimage' not in sys.argv and find_key(HERE):
            print('  일러스트 그리는 중... (그림 2장, 1~2분)')
            ill=illustrate.make(brief,tmp/'ill',find_key(HERE),HERE)
        cards_v2.render(brief,out,ill)
    except Exception as ex:
        print('  (새 카드 디자인 실패, 기본 카드로 만듭니다):',type(ex).__name__,str(ex)[:200])
        try:
            f=es.save_evidence_carousel(pack,tmp/'c',None)
        except ValueError:
            # 제목이 길어 칸에 안 들어가면 줄여서 다시 시도
            c=brief.get('cover',{}); t=c.get('title') or brief.get('topic','')
            for n in (24,18,14):
                try:
                    c['title']=t[:n]; brief['cover']=c
                    pack=build_pack_from_brief(brief)
                    f=es.save_evidence_carousel(pack,tmp/'c',None); break
                except ValueError: f=None
            if f is None: raise
        for i,p in enumerate(sorted(f.glob('carousel_0*.png')),1): shutil.copy(p,out/f'카드{i:02d}.png')
    if 'shorts' in brief:
        voiced=build_shorts_v2(brief,out,tmp)
        post=brief['post']
        src='\n'.join(f"출처: {x['name']}\n{x['url']}" for x in brief['sources'])
        note='※ 대상과 조건은 출처 원문에서 꼭 확인하세요.'
        (out/'인스타_캡션.txt').write_text('\n'.join(post['insta'])+'\n\n'+note+'\n\n'+src+'\n\n저장해 두고 필요할 때 꺼내 보세요 🔖\n\n'+post['tags']+'\n',encoding='utf-8')
        (out/'유튜브_설명.txt').write_text(post['yt_title']+'\n\n'+'\n'.join(post['insta'][1:])+'\n\n'+note+'\n\n'+src+'\n\n#Shorts '+post['tags']+'\n',encoding='utf-8')
        write_threads(brief,out)
        shutil.rmtree(tmp,ignore_errors=True)
        return voiced
    cover=(brief['cover']['eyebrow'],brief['cover']['title'],brief['cover']['title']+'. '+brief['cover']['subtitle'],'question')
    cand=[];n=0
    for si,sec in enumerate(brief['sections']):
        for k,it in enumerate(sec['items'][:2]):
            cand.append((n,k,(sec['title'][:14],it['heading'],it['detail'],'checklist'))); n+=1
    # 표지 문구의 숫자는 본문 항목 어딘가에 있어야 합니다(근거 없는 숫자 방지).
    _num=lambda t:set(re.findall(r'\d[\d,.]*',t))
    _body=' '.join(it['detail'] for sec in brief['sections'] for it in sec['items'])
    if not _num(cover[2])<=_num(_body+' '+brief['topic']):
        raise ValueError('표지 문구에 본문에 없는 숫자가 있습니다: '+', '.join(sorted(_num(cover[2])-_num(_body))))
    def pick(budget):
        chosen=set(); used=len(cover[2])
        for pri in (0,1):
            for order,k,row in cand:
                if k!=pri: continue
                if used+len(row[2])<=budget or len(chosen)<3:
                    chosen.add(order); used+=len(row[2])
        return [cover]+[row for order,k,row in cand if order in chosen]
    urls=[x['url'] for x in brief['sources']]
    def make_plan(rows):
        scenes=[Scene(*r) for r in rows]
        topic=Topic(brief['topic'],[r[2] for r in rows],urls,'생활경제',False)
        return Plan(topic,scenes,'WARN',[],datetime.now(timezone.utc).isoformat(),mode='quick')
    def run(plan,silent,tag,engine='sapi'):
        return produce(plan,tmp/('v_%s'%tag),HERE/'app',silent_preview=silent,
                       target_seconds=32,render_size=(1080,1920),fps=24,tts_engine=engine,speech_rate=0)
    # 음성 엔진 순서: OpenAI(키 파일이 있을 때만) -> 윈도우 무료 음성 -> 자막만.
    # 음성 길이는 30~35초여야 하므로, 실제 길이를 보고 글자 수 예산을 스스로 조정해 다시 만듭니다.
    engines=(['openai'] if find_key(HERE) else [])+['sapi']
    job=None; voiced=''
    if VOICE:
        for engine in engines:
            budget=230 if engine=='openai' else 190
            for attempt in range(3):
                try:
                    job=run(make_plan(pick(budget)),False,'%s%d'%(engine,attempt),engine); voiced=engine; break
                except Exception as e:
                    msg=str(e); m=re.search(r'음성은\s*([0-9.]+)\s*초',msg)
                    if m:
                        secs=float(m.group(1)); budget=int(budget*32.0/secs*0.97)
                        print(f'  ({engine} 음성 {secs:.0f}초 → 길이를 조정해 다시 만듭니다)')
                        continue
                    print(f'  ({engine} 음성 실패):',msg[:150]); break
            if job is not None: break
        if job is None: print('  (음성을 만들지 못해 자막만 있는 영상으로 만듭니다)')
    if job is None:
        job=run(make_plan(pick(190)),True,'silent')
    shutil.copy(Path(job)/'youtube_shorts_1080x1920.mp4',out/'쇼츠영상.mp4')
    post=brief['post']
    src='\n'.join(f"출처: {x['name']}\n{x['url']}" for x in brief['sources'])
    note='※ 대상과 조건은 출처 원문에서 꼭 확인하세요.'
    (out/'인스타_캡션.txt').write_text('\n'.join(post['insta'])+'\n\n'+note+'\n\n'+src+'\n\n저장해 두고 필요할 때 꺼내 보세요 🔖\n\n'+post['tags']+'\n',encoding='utf-8')
    (out/'유튜브_설명.txt').write_text(post['yt_title']+'\n\n'+'\n'.join(post['insta'][1:])+'\n\n'+note+'\n\n'+src+'\n\n#Shorts '+post['tags']+'\n',encoding='utf-8')
    shutil.rmtree(tmp,ignore_errors=True)
    return voiced

def write_threads(brief, out):
    post=brief['post']
    body='\n'.join(l for l in post['insta'] if l.strip())
    name=brief['sources'][0]['name'] if brief.get('sources') else ''
    tags=' '.join(('#'+t.lstrip('#')) for t in post['tags'].split()[:3])
    tail='\n\n출처: '+name+'\n'+tags
    text=body[:max(0,490-len(tail))].rstrip()+tail
    (out/'쓰레드_글.txt').write_text(text+'\n',encoding='utf-8')
    if brief.get('sources') and brief['sources'][0].get('url'):
        (out/'쓰레드_링크.txt').write_text(brief['sources'][0]['url']+'\n',encoding='utf-8')

def voice_samples():
    key=find_key(HERE)
    if not key: print('먼저 키등록.bat 으로 OpenAI 키를 등록하세요.'); return 1
    out=HERE/'output'/'voice_samples'; out.mkdir(parents=True,exist_ok=True)
    text=ko_speak('2027년 최저임금은 시간급 10,700원입니다. 올해보다 380원, 3.7% 올랐고, 내년 1월 1일부터 적용됩니다.')
    for v in ('ash','onyx','echo','sage','shimmer','coral','nova'):
        try:
            _otts._VOICE_NOW[0]=v
            (out/f'{v}.mp3').write_bytes(_request_audio(key,text,''))
            print('만들었습니다:',v)
        except Exception as e: print('실패:',v,str(e)[:100])
    print('output\\voice_samples 폴더의 mp3 를 들어 보고 마음에 드는 이름을 고르세요.')
    return 0

def main():
    if '--voices' in sys.argv: return voice_samples()
    folder=HERE/'주제'
    if '--dir' in sys.argv:
        folder=HERE/sys.argv[sys.argv.index('--dir')+1]
    files=sorted(folder.glob('*.json'))
    if not files: print(f'{folder.name} 폴더에 .json 파일이 없습니다.'); return 1
    stamp=datetime.now().strftime('%Y%m%d')
    ok=0
    for p in files:
        out=HERE/'output'/f'{stamp}_{p.stem}'
        print('만드는 중:',p.stem)
        try:
            v=build_one(p,out); ok+=1
            print('  완료:',out,('(음성: %s)'%v) if v else '(자막만)')
        except Exception as e:
            print('  실패:',e); traceback.print_exc()
    print(f'\n{ok}/{len(files)}개 완료. output 폴더를 열어 확인하세요.')
    if folder.name=='today' and ok:        # 쿠팡 링크: 어떤 .bat 로 실행해도 여기서 같이 처리
        import subprocess
        for name in ('coupang_attach.py',):
            if (HERE/name).is_file():
                try: subprocess.run([sys.executable,str(HERE/name)],cwd=str(HERE),timeout=900)
                except Exception as e: print('  (%s 실행 실패: %s)'%(name,str(e)[:100]))
    return 0 if ok==len(files) else 2
sys.exit(main())
