"""An optional, explicit, paid API request. No online access by default."""
import os, json, urllib.request, urllib.error

API='https://api.openai.com/v1/responses'

def request_draft(topic, model='gpt-4.1-mini') -> list[str]:
    """Call only from an explicit UI click + positive cost-consent confirmation.

    The returned draft is UNVERIFIED even if sources were supplied.
    """
    key=os.environ.get('OPENAI_API_KEY','').strip()
    if not key:
        raise RuntimeError('환경 변수 OPENAI_API_KEY가 없습니다. API 호출이 실행되지 않았습니다.')
    prompt=(
        '아래 제공된 핵심 내용만 사용하여 한국어 생활정보 쇼츠 장면별 음성 원고 5개를 작성하세요. '
        '외부 정보, 새 통계, 금액·날짜·정책 조건 등을 만들지 마세요. '
        '출처 URL 자체가 주장 검증을 의미하지 않습니다. 광고나 수익 약속을 하지 마세요. '
        'JSON 객체 하나만 출력하세요. 형식: {"scenes":["장면1", "장면2", "장면3", "장면4", "장면5"]}. '
        '5개 장면 합계 내레이션 약 40~60초 분량으로 짧고 명확하게 작성하세요.\n'
        +json.dumps({'title':topic.title,'points':topic.points,'sources':topic.sources},ensure_ascii=False)
    )
    payload={'model':model,'input':prompt,'max_output_tokens':750}
    data=json.dumps(payload,ensure_ascii=False).encode('utf-8')
    req=urllib.request.Request(API,data=data,headers={'Content-Type':'application/json',
                                            'Authorization':'Bearer '+key},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=75) as r:
            response=json.loads(r.read())
    except urllib.error.HTTPError as err:
        body=err.read().decode('utf-8',errors='replace')
        raise RuntimeError(f'AI API HTTP {err.code}: '+body[:500]) from err
    except (urllib.error.URLError, TimeoutError) as err:
        raise RuntimeError('인터넷 연결 실패 또는 응답 시간 초과. 연결 상태를 확인하세요.') from err
    strings=[]
    for item in response.get('output',[]):
        for piece in item.get('content',[]):
            if piece.get('type')=='output_text': strings.append(piece.get('text',''))
    text=''.join(strings).strip()
    if text.startswith('```'):
        text=text.strip('`\n ')
        if text.startswith('json'): text=text[4:].strip()
    parsed=json.loads(text)
    scenes=parsed.get('scenes',[])
    if not isinstance(scenes,list) or len(scenes)!=5 or any(not isinstance(s,str) or not s.strip() or len(s)>400 for s in scenes):
        raise RuntimeError('AI 원고의 장면 수/형식이 맞지 않습니다. 과금된 호출은 되돌릴 수 없습니다.')
    return scenes
