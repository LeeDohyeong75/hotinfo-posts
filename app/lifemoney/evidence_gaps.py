"""Pilot20: evidence inventory, not automatic entitlement/truth verification."""
from copy import deepcopy
import re
from urllib.parse import urlsplit
from .topic_research import research_official_sources, extract_candidates, find_public_official_candidates, MAX_REVIEW_CANDIDATES
from .fact_verification import fetch_official_page
from .candidate_quality import merge_candidates, evaluate

FIELDS={'target':'대상','amount':'금액','conditions':'신청 조건','procedure':'절차','date':'기준일'}
PATTERNS={
 'target':r'대상|자격|가구|고객', 'amount':r'\d[\d,.]*\s*(?:원|%)',
 'conditions':r'조건|제외|이상|이하|요건|경우',
 'procedure':r'입력|클릭|접속|신청|메뉴|조회',
 'date':r'20\d{2}\s*[년./-]\s*\d{1,2}\s*[월./-]\s*\d{1,2}',
}

def analyze_gaps(report, reviewed=None):
 reviewed=reviewed or {}
 fields={k:{'label':v,'matches':[],'confirmed':False} for k,v in FIELDS.items()}
 for sid,snap in report.get('source_snapshots',{}).items():
  normalized=' '.join(snap.get('text','').split())
  # Supporting facts may be useful even when not actionable enough for a card.
  for text in re.split(r'(?<=[.!?。])\s+',normalized):
   assessment=evaluate(text,text,normalized,report.get('topic',''))
   if assessment['scores']['topic_relevance']<30:continue
   if any('세부 주제' in reason or '홍보' in reason for reason in assessment['relevance_evaluation']['excluded_reasons']):continue
   for key,pattern in PATTERNS.items():
    if re.search(pattern,text):
     match={'source_id':sid,'url':snap['url'],'original':text}
     if match not in fields[key]['matches']:fields[key]['matches'].append(match)
 for k,v in fields.items():
  v['confirmed']=bool(v['matches'] and reviewed.get(k))
  v['state']='확인 완료(사용자)' if v['confirmed'] else ('원문 단서 있음 · 확인 필요' if v['matches'] else '추가 근거 필요')
 missing=[v['label'] for v in fields.values() if not v['confirmed']]
 status='BLOCK' if not report.get('source_records') or not report.get('candidates') else ('WARN' if missing or report.get('errors') or report.get('manual_source_review_required') else 'PASS')
 return {'status':status,'fields':fields,'missing':missing,'automatic_fact_verification':False,
         'publication_approved':False,'card_ready':status=='PASS' and len(report.get('candidates',[]))>=3,
         'manual_source_review_required':bool(report.get('manual_source_review_required')),
         'note':'PASS는 사용자 확인을 포함한 근거 점검 상태이며 최신성 보증·게시 승인이 아닙니다.'}

def recommend_sources(report, *, searcher=find_public_official_candidates):
 gaps=analyze_gaps(report)
 query=report['topic']+' '+ ' '.join(gaps['missing'])
 result=searcher(query[:90])
 from .research_support import rank_results
 return rank_results(result,report)

def append_sources(report, approved_urls, *, fetcher=fetch_official_page):
 if not approved_urls:raise ValueError('읽을 공식 URL을 선택하세요.')
 used={r['url'] for r in report.get('source_records',[])}
 if any(u in used for u in approved_urls):raise ValueError('이미 읽은 주소입니다.')
 if len(used)+len(approved_urls)>9:raise ValueError('총 9개 자료까지만 누적합니다.')
 added=research_official_sources(report['topic'],approved_urls,fetcher=fetcher)
 return _merge_sources(report,added)

def _merge_sources(report,added):
 out=deepcopy(report);out['errors']=deepcopy(added['errors'])
 out.setdefault('retrieval_history',[]).append({'requested_urls':list(added['requested_urls']),'errors':deepcopy(added['errors'])})
 for record in added['source_records']:
  old_id=record['id'];new_id='S'+str(len(out['source_records'])+1)
  out['source_records'].append({**record,'id':new_id})
  out['source_snapshots'][new_id]=added['source_snapshots'][old_id]
 pool=[]
 for record in out['source_records']:
  snap=out['source_snapshots'][record['id']]
  pool+=extract_candidates({**snap,'sha256':record['sha256'],'retrieved_at':record['retrieved_at']},out['topic'],record['id'])
 out['candidates']=merge_candidates(pool,MAX_REVIEW_CANDIDATES)
 out['candidate_display_limit']=MAX_REVIEW_CANDIDATES
 out['status']='REVIEW_REQUIRED' if pool else 'INSUFFICIENT_PRACTICAL_EVIDENCE'
 out['automatic_fact_verification']=False;out['automatic_publication']=False
 out['evidence_gap_review']=analyze_gaps(out)
 return out


def append_manual_source(report,url,text,*,confirmed=False):
 """User browser copy, explicitly unverified. No network call or inferred facts."""
 from .fact_verification import build_manual_source_snapshot
 from .research_support import url_key
 if not confirmed:raise ValueError('브라우저 원문과 출처 URL 확인에 동의해야 합니다.')
 page=build_manual_source_snapshot(url,text)
 if len(report.get('source_records',[]))>=9:raise ValueError('총 9개 자료까지만 누적합니다.')
 if any(url_key(r['url'])==url_key(url) for r in report.get('source_records',[])):
  raise ValueError('이미 수집한 URL입니다. 기존 원문을 덮어쓰지 않습니다.')
 if any(r.get('sha256')==page['sha256'] for r in report.get('source_records',[])):
  raise ValueError('이미 수집한 원문과 동일합니다.')
 sid='S1'
 record={k:page[k] for k in ('url','retrieved_at','sha256','source_method')}
 record.update(id=sid,name=urlsplit(url).hostname,user_confirmed_copy=True)
 added={'requested_urls':[url],'errors':list(report.get('errors',[])),
        'source_records':[record],'source_snapshots':{sid:{'url':url,'text':page['text'],
        'source_method':page['source_method'],'note':'사용자가 브라우저에서 복사한 글. 서버 원문 동일성·최신성 미검증'}}}
 out=_merge_sources(report,added)
 out['manual_source_review_required']=True
 out['evidence_gap_review']=analyze_gaps(out)
 return out
