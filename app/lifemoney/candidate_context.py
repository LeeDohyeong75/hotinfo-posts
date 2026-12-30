"""Browser-candidate context and staged diagnostics, without network or evidence writes."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from .fact_verification import validated_url
from .search_policy import family, issuer, assess


def browser_context(visible_topic, report):
    current=' '.join(str(visible_topic).split())
    if not 4<=len(current)<=90:
        raise ValueError('먼저 ① 카드뉴스 주제를 4~90자로 입력하세요. 추가 검색어만으로는 후보를 판정하지 않습니다.')
    if report:
        saved=' '.join(str(report.get('topic','')).split())
        if current!=saved:
            raise ValueError('화면 주제와 기존 원문의 주제가 다릅니다. 기존 원문과 편집 내용은 보존했습니다. 기존 주제로 맞춘 뒤 추가 자료를 선택하세요.')
        return report
    return {'topic':current}


def inspect_candidate(topic, title, url, *, visible_topic=None, report_topic=None):
    record={'schema':'BROWSER_CANDIDATE_V1','build':'Pilot20 Hotfix7',
        'created_at':datetime.now(timezone.utc).isoformat(),
        'topic_used':topic,'visible_topic':visible_topic,'report_topic':report_topic,
        'topic_family':family(topic),'original_title':title,'original_url':url,
        'security':'NOT_CHECKED','institution':'NOT_CHECKED','title_relevance':'NOT_CHECKED',
        'source_collection':'NOT_ATTEMPTED','freshness':'UNVERIFIED',
        'publication_approved':False,'search_results_are_not_evidence':True}
    # Identifies the actually imported code, helping diagnose a different app folder.
    record['code_files']={}
    for name in ('candidate_context.py','search_policy.py','research_support.py','topic_research_ui.py','fact_verification.py'):
        p=Path(__file__).resolve().parent/name
        record['code_files'][name]={'path':str(p),'sha256':sha256(p.read_bytes()).hexdigest()}
    try:
        validated_url(url,resolve_dns=False)
        record['security']='STATIC_URL_ALLOWED_DNS_NOT_CHECKED'
        record['hostname']=urlsplit(url).hostname
        name=issuer(topic,url)
        record['institution']='TOPIC_ISSUER_MATCH' if name else 'TOPIC_ISSUER_MISMATCH'
        record['institution_name']=name
        if name:
            result=assess(topic,title,url)
            record['title_relevance']='RELATED_CANDIDATE' if result['allowed'] else 'REVIEW_OR_EXCLUDE'
            record['reason']=result['reason']
        else:
            record['reason']='현재 판정 주제에 해당 기관이 연결되지 않았습니다. 화면 주제와 판정 주제를 확인하세요.'
    except (ValueError,TypeError) as exc:
        record['security']='REJECTED';record['reason']=str(exc)
    return record
