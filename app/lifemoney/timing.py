"""Original-text captions driven by SAPI events, not equal-duration allocation."""
import re

def full_script(scenes):
    raw='';spans=[]
    for scene in scenes:
        if raw:raw+=' '
        start=len(raw);raw+=' '.join(scene.narration.split());spans.append((start,len(raw)))
    return raw,spans

def locate_chunks(text,chunks):
    positions=[i for i,c in enumerate(text) if not c.isspace()]
    compact=''.join(text.split());cursor=0;spans=[]
    for chunk in chunks:
        part=''.join(chunk.split())
        if compact[cursor:cursor+len(part)]!=part:raise ValueError('자막 분할 중 원고 불일치')
        spans.append((positions[cursor],positions[cursor+len(part)-1]+1));cursor+=len(part)
    if cursor!=len(compact):raise ValueError('자막 원고 일부 누락')
    return spans

def event_boundary(offset,events,active_end):
    # Prefer a genuine word onset. Repeated offsets (e.g. normalized dates) remain one phrase.
    for event in events:
        if event['start']>=offset:return event['time']
    return active_end

def align(scenes,payload,factor,wrap):
    text,scene_spans=full_script(scenes)
    if payload['source']!=text:raise ValueError('음성 원고와 영상 원고가 다릅니다.')
    events=payload['events'];metrics=payload['metrics']
    if not events:raise ValueError('발화 시점이 없습니다.')
    boundaries=[0.0]+[event_boundary(start,events,metrics['active_end'])/factor for start,_ in scene_spans[1:]]+[metrics['duration']/factor]
    if any(b<=a for a,b in zip(boundaries,boundaries[1:])):raise ValueError('장면 경계에 대응하는 발화 시점이 부족합니다. 원고를 단어 경계에서 나눠 주세요.')
    cues=[]
    for index,scene in enumerate(scenes):
        clean=' '.join(scene.narration.split())
        chunks=wrap(clean);spans=locate_chunks(clean,chunks)
        starts=[event_boundary(scene_spans[index][0]+a,events,metrics['active_end'])/factor for a,_ in spans]
        end=min(boundaries[index+1],metrics['active_end']/factor)
        stops=starts[1:]+[end]
        if any(b-a<.12 for a,b in zip(starts,stops)):raise ValueError('자막 표시 시간이 너무 짧거나 발화 시점이 부족합니다. 원고를 줄이거나 숫자 표기를 정리하세요.')
        cues.extend((a,b,c) for a,b,c in zip(starts,stops,chunks))
    return [b-a for a,b in zip(boundaries,boundaries[1:])],cues

def preview_durations(scenes,target):
    # Explicitly simulation-only: character-weighted pacing, with a short hook.
    intro=min(3.0,target/len(scenes));end=min(3.5,target/len(scenes))
    weights=[max(1,len(''.join(s.narration.split()))) for s in scenes[1:-1]]
    mid=target-intro-end
    values=[mid*w/sum(weights) for w in weights]
    if 2*len(weights)<=mid<=4*len(weights):
        # Bounded weighted allocation for silent previews only.
        values=[min(4,max(2,x)) for x in values]
        for _ in range(30):
            remaining=mid-sum(values)
            if abs(remaining)<1e-8:break
            movable=[i for i,x in enumerate(values) if (remaining>0 and x<4) or (remaining<0 and x>2)]
            if not movable:break
            for i in movable:values[i]=min(4,max(2,values[i]+remaining/len(movable)))
    return [intro]+values+[end]
