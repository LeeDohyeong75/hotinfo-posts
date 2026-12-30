# -*- coding: utf-8 -*-
"""카드용 일러스트를 OpenAI 이미지 API로 만듭니다(키 파일이 있을 때만). 글자는 그림에 넣지 않고 프로그램이 따로 얹습니다."""
from __future__ import annotations
import json, base64, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime

ENDPOINT = 'https://api.openai.com/v1/images/generations'
STYLE = ('Friendly, polished semi-realistic 3D-style illustration for a Korean social media news card, soft light-blue and cream '
         'palette, bright and clean, high quality, portrait composition with the main subject in the lower two thirds and calm '
         'empty space at the top. No text, no letters, no numbers, no logos, no brand names, no real people or celebrities, '
         'no existing characters or mascots.')


def _model(base):
    for d in (Path(base), Path(base).parent):
        f = d / 'openai_image_model.txt'
        if f.is_file():
            v = f.read_text(encoding='utf-8-sig').strip().splitlines()
            if v and v[0].strip(): return v[0].strip()
    return 'gpt-image-1'


def _quality(base):
    for d in (Path(base), Path(base).parent):
        f = d / 'openai_image_quality.txt'
        if f.is_file():
            v = f.read_text(encoding='utf-8-sig').strip().splitlines()
            if v and v[0].strip() in ('low', 'medium', 'high'): return v[0].strip()
    return 'medium'


def _request(key, prompt, model, quality):
    if model.startswith('dall-e'):
        payload = {'model': model, 'prompt': prompt, 'size': '1024x1792', 'response_format': 'b64_json', 'n': 1}
        if model == 'dall-e-3': payload['quality'] = 'hd' if quality == 'high' else 'standard'
    else:
        payload = {'model': model, 'prompt': prompt, 'size': '1024x1536', 'quality': quality, 'n': 1}
    body = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(ENDPOINT, data=body, method='POST',
                                 headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            data = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        msg = ''
        try: msg = json.loads(e.read().decode('utf-8', 'replace')).get('error', {}).get('message', '')
        except Exception: pass
        raise RuntimeError('HTTP %s %s' % (e.code, msg[:160])) from None
    except urllib.error.URLError as e:
        raise RuntimeError('연결 실패: ' + str(e.reason)[:100]) from None
    item = data['data'][0]
    if item.get('b64_json'): return base64.b64decode(item['b64_json'])
    if item.get('url'):
        with urllib.request.urlopen(item['url'], timeout=120) as r: return r.read()
    raise RuntimeError('이미지가 비어 있습니다.')


def prompts(brief):
    p = brief.get('illustration') or {}
    topic = brief.get('topic', '')
    c = p.get('cover') or ('A relatable Korean person in everyday clothes looking at a smartphone with a curious or concerned expression, '
                           'surrounded by simple objects that symbolize the topic "%s" (documents, calendar, coins, bills, a checklist).' % topic)
    k = p.get('closing') or ('Simple objects that symbolize saving and checking information about "%s": a checklist, a bookmark, '
                              'a calendar and a smartphone, arranged neatly, no people.' % topic)
    return {'cover': c + ' ' + STYLE, 'closing': k + ' ' + STYLE}


PREFER = ('gpt-image-2', 'gpt-image-1.5', 'gpt-image-1', 'gpt-image-1-mini', 'chatgpt-image-latest', 'dall-e-3')


def available_models(key):
    req = urllib.request.Request('https://api.openai.com/v1/models', headers={'Authorization': 'Bearer ' + key})
    with urllib.request.urlopen(req, timeout=60) as r:
        return {m['id'] for m in json.loads(r.read().decode('utf-8')).get('data', [])}


def pick_model(key, base, log=print):
    """쓸 수 있는 이미지 모델을 찾습니다. 한 번 찾으면 openai_image_model.txt 에 저장합니다."""
    try:
        have = available_models(key)
    except Exception as e:
        log('  (이미지 모델 목록 확인 실패: %s)' % str(e)[:80]); return None
    for m in PREFER:
        if m in have:
            try: (Path(base) / 'openai_image_model.txt').write_text(m + '\n', encoding='utf-8')
            except Exception: pass
            log('  (이미지 모델 자동 선택: %s)' % m)
            return m
    import re as _re
    rest = sorted(x for x in have if x.startswith('gpt-image') and not _re.search(r'\d{4}-\d\d-\d\d|flare|sunburst|preview|alpha|beta', x))
    if rest:
        m = rest[0]
        try: (Path(base) / 'openai_image_model.txt').write_text(m + '\n', encoding='utf-8')
        except Exception: pass
        log('  (이미지 모델 자동 선택: %s)' % m)
        return m
    log('  (이 OpenAI 계정에서 쓸 수 있는 이미지 모델이 없습니다: %s)' % ', '.join(sorted(x for x in have if 'image' in x or 'dall' in x)) or '없음')
    return None


def make(brief, folder, key, base, log=print):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    out = {}
    if not key: return out
    model, q = _model(base), _quality(base)
    tried_pick = False
    for name, prompt in prompts(brief).items():
        try:
            try:
                png = _request(key, prompt, model, q)
            except RuntimeError as e:
                if ('does not exist' in str(e) or 'HTTP 404' in str(e) or 'must be verified' in str(e)) and not tried_pick:
                    tried_pick = True
                    m2 = pick_model(key, base, log)
                    if not m2 or m2 == model: raise
                    model = m2
                    png = _request(key, prompt, model, q)
                else:
                    raise
            f = folder / (name + '.png'); f.write_bytes(png); out[name] = str(f)
            try:
                with open(Path(base) / 'openai_usage.log', 'a', encoding='utf-8') as lg:
                    lg.write('%s image %s %s %s\n' % (datetime.now().isoformat(timespec='seconds'), model, q, name))
            except Exception: pass
        except Exception as e:
            log('  (일러스트 %s 실패: %s)' % (name, str(e)[:120]))
    return out
