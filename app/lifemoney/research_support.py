"""Local discovery hints and failure guidance. Search metadata is never evidence."""
import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, unquote
from .fact_verification import validated_url
from .search_policy import assess, issuer
from .search_diagnostics import attach_diagnostics

HINTS={'대상':r'대상|자격|가구|고객','금액':r'금액|할인|요금|지원금|감면',
       '신청 조건':r'조건|자격|대상|요건','절차':r'신청|방법|조회|메뉴|절차|확인|안내',
       '기준일':r'기준일|시행|개정|적용일|공고'}

def url_key(url):
 u=urlsplit(validated_url(url,resolve_dns=False))
 query=[(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
 return urlunsplit(('https',u.netloc.lower(),u.path.rstrip('/') or '/',urlencode(sorted(query)),''))

def title_key(text):
 text=re.sub(r'한국전력공사|한국전력|한전|공식|홈페이지','',text)
 text=text.replace('전기 요금','전기요금').replace('신청 방법','신청 절차')
 return re.sub(r'[^가-힣a-z0-9]','',text.lower())

def rank_results(result,report):
 from .evidence_gaps import analyze_gaps
 reviewed={k:v.get('confirmed',False) for k,v in report.get('evidence_gap_review',{}).get('fields',{}).items()}
 missing=analyze_gaps(report,reviewed)['missing'];topic=report.get('topic','')
 used={url_key(r['url']) for r in report.get('source_records',[])}
 failed={url_key(u) for u in report.get('discovery_excluded_urls',[])}
 old_titles=[title_key(r.get('discovery_title','')) for r in report.get('source_records',[])]
 excluded=[];ranked=[]
 raw=list(result.get('raw_results',result.get('results',[])))
 terms=[w for w in re.findall(r'[가-힣A-Za-z0-9]{2,}',topic) if w not in ('방법','확인','절약과')]
 electric=any(w in topic for w in ('전기','한전'))
 for index,original_row in enumerate(raw):
  row={**original_row,'candidate_id':original_row.get('candidate_id',str(index+1))}
  # P21_P3_DIAG: a wrong search-engine response is NOT a TLS/security failure.
  if row.get('response_content_status')=='SEARCH_RESPONSE_IRRELEVANT':
   excluded.append({**row,'stage':'response_irrelevant','reason':'SEARCH_RESPONSE_IRRELEVANT: 요청 주제와 맞지 않는 검색 응답'});continue
  try:key=url_key(row['url'])
  except Exception:excluded.append({**row,'stage':'security','reason':'공식 HTTPS 정책 불일치'});continue
  title=row.get('title','');path=unquote(urlsplit(key).path+'?'+urlsplit(key).query)
  evidence=title+' '+path;tk=title_key(title)
  reason=None;stage='relevance'
  if key in used:reason='이미 수집한 URL';stage='duplicate'
  elif key in failed:reason='직전 수집 실패 URL · 다른 문서 재검색에서 제외';stage='retry_exclusion'
  elif electric and re.search('재생에너지|태양광|풍력|채용|입찰',title) and not re.search('전기요금|요금할인|요금감면',title):reason='전기요금 혜택 주제와 관련성 낮음'
  elif tk and len(tk)>=8 and any(SequenceMatcher(None,tk,old).ratio()>=.92 and re.findall(r'\d+',tk)==re.findall(r'\d+',old) for old in old_titles):reason='이미 수집한 문서와 제목 의미 중복';stage='duplicate'
  if reason:excluded.append({**row,'stage':stage,'reason':reason});continue
  if not issuer(topic,row['url']):
   excluded.append({**row,'stage':'institution','reason':'주제에 적합한 공식기관 도메인이 아님'});continue
  assessment=assess(topic,title,row['url'])
  if not assessment['allowed']:
   excluded.append({**row,'stage':'relevance','reason':assessment['reason'],
     'review_required':assessment.get('review_required',False),'relevance_status':assessment.get('relevance_status','UNRELATED')});continue
  title_hits=sum(t in title for t in terms);url_hits=sum(t.lower() in path.lower() for t in terms)
  main=urlsplit(key).path.lower() in ('','/','/index.html','/index.do','/main.do','/main','/home') and not urlsplit(key).query
  score=30+title_hits*12+(5 if assessment['path_match'] else 0)
  if electric and re.search('전기요금|요금할인|요금감면',evidence):score+=25
  hints=[k for k,p in HINTS.items() if k in missing and re.search(p,evidence)]
  score+=min(12,4*len(hints))  # PILOT21_DISCOVERY_P1 · provisional title/URL hints only
  ranked.append({**row,'rank_score':score,'title_relevance':title_hits,'url_relevance':url_hits,
    'institution':assessment['institution'],'topic_assessment':assessment['reason'],
    'relevance_status':assessment.get('relevance_status','RELATED_CANDIDATE'),
    'original_title':original_row.get('original_title',title),'original_url':original_row.get('original_url',row['url']),
    'possible_fields':hints,'source':urlsplit(key).hostname,'reference_date':'미확인 · 원문 확인 필요',
    'reason':assessment['reason']+' / 부족 항목 보완 추정: '+(', '.join(hints) or '판단 불가'),
    'search_results_are_not_evidence':True,'_key':key,'_title':tk})
 selected=[]
 for row in sorted(ranked,key=lambda r:r['rank_score'],reverse=True):
  duplicate=next((r for r in selected if r['_key']==row['_key'] or (len(row['_title'])>=8 and SequenceMatcher(None,r['_title'],row['_title']).ratio()>=.92 and re.findall(r'\d+',r['_title'])==re.findall(r'\d+',row['_title']))),None)
  if duplicate:
   excluded.append({**{k:v for k,v in row.items() if not k.startswith('_')},'stage':'duplicate','reason':'동일 URL 또는 제목 의미 중복','retained_url':duplicate['url']});continue
  selected.append(row)
 limit=max(0,int(result.get('max_results',10)))
 for row in selected[limit:]:excluded.append({**{k:v for k,v in row.items() if not k.startswith('_')},'stage':'limit','reason':'표시 개수 제한'})
 selected=[{k:v for k,v in r.items() if not k.startswith('_')} for r in selected[:limit]]
 return attach_diagnostics(result,raw,excluded,selected)

def failure_info(message):
 text=str(message)
 for code,pattern,advice in [
  ('DNS',r'DNS|도메인 주소','인터넷/DNS 상태를 확인하거나 다른 공식 문서를 재검색하세요.'),
  ('TIMEOUT',r'시간 초과|timed out|Timeout','잠시 후 재시도하거나 다른 공식 문서를 재검색하세요.'),
  ('TLS',r'인증서|SSL|TLS','날짜와 인증서 설정을 확인하세요. 인증서 검사를 끄지 마세요.'),
  ('REDIRECT',r'리다이렉트','브라우저에서 최종 공식 HTTPS 주소를 확인하세요.'),
  ('RATE_LIMIT',r'429','요청 제한입니다. 기다린 뒤 다시 시도하세요.'),
  ('ACCESS_DENIED',r'401|403','자동 접속 제한일 수 있습니다. 브라우저에서 열리면 원문을 붙여넣으세요.'),
  ('NOT_FOUND',r'404','문서가 없거나 이동했습니다. 다른 공식 문서를 재검색하세요.'),
  ('SERVER',r'HTTP 5\d\d','공식 사이트 서버 오류입니다. 다른 문서를 재검색하세요.'),
  ('JS_OR_EMPTY',r'JS|텍스트가 거의|본문이 너무 짧','JS 또는 빈 본문일 수 있습니다. 브라우저에서 본문을 복사해 붙여넣으세요.'),
  ('UNSUPPORTED',r'PDF|600KB|HTML/텍스트','지원되지 않는 형식/크기입니다. 공식 HTML 안내문을 찾거나 브라우저 본문을 붙여넣으세요.'),
  ('SECURITY',r'HTTPS|사설|내부 네트워크|도메인.*조회|IP 주소','허용된 공식 HTTPS 문서를 사용하세요. 보안 정책은 우회하지 않습니다.')]:
  if re.search(pattern,text,re.I):return {'code':code,'message':text,'advice':advice}
 return {'code':'UNKNOWN','message':text,'advice':'원인을 확정할 수 없습니다. 다른 공식 문서를 재검색하거나 브라우저에서 확인 후 원문을 붙여넣으세요.'}
