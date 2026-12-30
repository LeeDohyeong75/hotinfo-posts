"""Count every returned occurrence exactly once; do not confuse empty RSS with failed HTTP."""
from collections import Counter
from datetime import datetime,timezone
STAGES=('security','institution','relevance','duplicate','retry_exclusion','limit','response_irrelevant')

def attach_diagnostics(result,raw,excluded,selected):
 counts=Counter(x['stage'] for x in excluded)
 counts={k:counts[k] for k in STAGES}
 final=len(selected);original=len(raw)
 assert original==sum(counts.values())+final,'검색 진단 집계 불일치'
 requests=result.get('requests',[])
 failed=sum(r['status']=='FAILED' for r in requests)
 success=sum(r['status']=='SUCCESS' for r in requests)
 if final:reason=f'관련 후보 {final}건. 원문 확인 전에는 근거가 아닙니다.'
 elif requests and not success:reason='검색 요청이 모두 실패했습니다. 연결/응답 형식 오류를 진단에서 확인하세요.'
 elif not original:reason='검색 엔진이 해석 가능한 원본 후보를 반환하지 않았습니다. 검색어·검색엔진 응답을 확인하세요.'
 else:
  labels={'security':'URL 보안','institution':'담당 기관 부적합','relevance':'주제 관련성 부족','duplicate':'중복/이미 수집','retry_exclusion':'직전 수집 실패','limit':'표시 개수 제한','response_irrelevant':'검색 응답 주제 불일치'}
  reason='원본 '+str(original)+'건 중 '+', '.join(labels[k]+' '+str(v)+'건' for k,v in counts.items() if v)+'으로 제외됐습니다.'
 content_success=sum(r.get('content_valid',False) for r in requests)
 irrelevant=sum(r.get('content_status')=='SEARCH_RESPONSE_IRRELEVANT' for r in requests)
 if irrelevant:reason+=' HTTP 정상 여부와 별개로 무관한 검색 응답 '+str(irrelevant)+'회 감지(SEARCH_RESPONSE_IRRELEVANT). '
 if result.get('fallback'):reason+=' 대체 무료 검색 버튼으로 다른 검색엔진을 브라우저에서 확인하세요.'
 if failed and success:reason+=f' 일부 검색 요청 {failed}건도 실패했습니다.'
 diagnosis={'schema':'SEARCH_DIAGNOSTICS_V2','created_at':datetime.now(timezone.utc).isoformat(),
  'request_count':len(requests),'successful_requests':success,'failed_requests':failed,
  'content_successful_requests':content_success,'irrelevant_response_count':irrelevant,
  'topic_unrelated_result_count':sum(r.get('topic_unrelated_count',0) for r in requests),
  'fallback':result.get('fallback'),'retry_limit':result.get('retry_limit',0),
  'raw_result_count':original,'excluded_counts':counts,'final_result_count':final,
  'count_identity_valid':original==sum(counts.values())+final,
  'summary':reason,'requests':requests,'raw_candidates':raw,'excluded_candidates':excluded,
  'selected_candidates':selected,'search_results_are_not_evidence':True}
 return {**result,'raw_results':raw,'results':selected,'excluded_results':excluded,'diagnostics':diagnosis,'search_results_are_not_evidence':True}
