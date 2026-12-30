"""Local, explainable ranking. Scores are heuristics, never truth probabilities."""
import re
from difflib import SequenceMatcher
from copy import deepcopy
from datetime import date

DOMAINS = {
 '전기': ('전기', '전기요금', '한전', '한국전력', '내 혜택 찾기', '에너지', '내 요금 진단', '복지할인', '요금할인', '할인', '대가족', '다자녀', '출산가구', '출산 가구', '사회복지', '기초생활', '차상위', '장애인'),
 '통신': ('통신', '휴대폰', '요금제', '선택약정', '단말기', '할인반환금'),
 '구독': ('구독', '무료 체험', '무료체험', '자동결제', '정기결제', '유료 전환'),
}
STOP = {'방법','확인','절약','혜택','안내','조건','매달','줄이기','생활경제','신청','조회','받는','있는'}
PROMO = re.compile(r'원스톱|획기적|번거로움|노력|전망|공식 오픈|캠페인|기부|혁신')
ACTION = re.compile(r'입력|클릭|접속|설치|조회|확인|비교|신청|해지|취소|문의|진단|계산|탭|선택|이동|누르')
PLACE = re.compile(r'홈페이지|앱|메뉴|화면|페이지|코너|기능|고객센터|설정|Google\s*Play|play\.google\.com|App\s*Store|https?://')
SPECIFIC = re.compile(r'가구원|가구|다자녀|대가족|출산가구|출산 가구|기초생활|차상위|장애인|자녀 수|종료일|결제일|체험\s*기간|결제\s*수단|유의사항|약정 기간|할인반환금|환불|단말기|요금제|조건|대상|금액|서류|자격|신청방법|할인율|할인액|고객번호|계약종별')
ELIGIBILITY = re.compile(r'다자녀|대가족|출산가구|출산 가구|기초생활|차상위|장애인|국가유공자|사회복지|가구원|자녀 수|신청 대상|지원 대상|할인 대상|구비서류|신청서류|제출서류')
BENEFIT = re.compile(r'전기요금|요금할인|복지할인|할인|감면|지원|신청|대상|자격|가구')

def subscription_focus(topic):
 compact=re.sub(r'\s+','',str(topic))
 return bool(re.search(r'무료체험|자동결제|구독취소|정기결제취소|구독해지|정기결제해지',compact))

def _store_removal(text):
 compact=re.sub(r'\s+','',str(text)).casefold()
 return bool('앱' in compact and re.search(
  r'(?:googleplay|appstore|구글플레이|플레이스토어|앱스토어|스토어)(?:에서|로부터).{0,15}(?:삭제|제거|게시중단|내려)',compact))

def _device_uninstall_warning(text):
 compact=re.sub(r'\s+','',str(text))
 return bool(not _store_removal(text) and re.search(
  r'앱.{0,15}(?:제거|삭제).{0,25}(?:구독|정기결제).{0,15}취소.{0,12}(?:않|아니|안)',compact))

def _subscription_scope(text, topic):
 """Prefer the requested task, never treat a shared billing word as intent."""
 if not subscription_focus(topic):return [],0
 compact=lambda s:re.sub(r'\s+','',str(s)).casefold()
 t,q=compact(text),compact(topic)
 reasons=[]
 if _store_removal(text) and not re.search(
     r'(?:googleplay|appstore|구글플레이|플레이스토어|앱스토어|스토어).{0,15}(?:삭제|제거|등록취소|게시중단|내려)',q):
  reasons.append('스토어에서 앱이 내려간 경우의 안내로, 기기에서 앱 삭제·무료 체험 확인 주제와 다름')
 unrelated=(
  (r'선불|업그레이드|다운그레이드',r'선불|업그레이드|다운그레이드|요금제(?:변경|전환)'),
  (r'요금제를전환|요금제에대해알아',r'요금제|전환|잔여'),
  (r'분할결제',r'분할결제'),
  (r'AppleCare'.casefold(),r'applecare|애플케어'),
  (r'재가입|재신청|결제재개|정기결제재개|다시구독',r'재가입|재신청|재개|다시구독'),
 )
 for claim,requested in unrelated:
  if re.search(claim,t) and not re.search(requested,q):
   reasons.append('무료 체험·자동결제 확인 주제와 다른 세부 절차')
   break
 priority=0
 if _device_uninstall_warning(text):
  priority=4
 elif re.search(r"(?:구독|정기결제)취소[’'\"」]?(?:를|을)?(?:탭|클릭|선택|누르)",t):
  priority=3
 elif re.search(r'(?:체험기간|종료일|결제일|무료체험)',t):
  priority=3
 elif re.search(r'취소|해지|자동전환|자동갱신',t):
  priority=2
 return reasons,priority

def topic_domains(topic):
 compact=lambda s:re.sub(r'\s+','',s)
 return [k for k,terms in DOMAINS.items() if any(compact(t) in compact(topic) for t in terms)]

def title_for(text, topic):
 # Use source menu names verbatim, never create an unobserved procedure.
 if _store_removal(text):
  return '스토어에서 삭제된 앱의 정기결제'
 if _device_uninstall_warning(text):
  return '앱 삭제와 정기결제 취소'
 if re.search(r'(?:구독|체험).{0,50}\d+\s*(?:시간|일).{0,15}전.{0,15}취소',text):
  return '체험 구독 취소 시점'
 quoted=re.findall(r'[‘「“\']([^’」”\']{2,24})[’」”\']',text)
 if quoted:return quoted[0]+' 안내'
 objects=re.findall(r'([가-힣A-Za-z0-9·]+(?:\s+[가-힣A-Za-z0-9·]+){0,2})(?:에서|에서는)\s',text)
 if objects:return objects[0][-24:]+' 이용 안내'
 for term in ('할인반환금','환불','무료 체험','유료 전환','결제일','종료일','약정 기간','선택약정','단말기','요금제','고객센터','해지','취소','신청'):
  if term in text:return term+' 확인 사항'
 words=text.split()
 return ' '.join(words[:4])[:32]+' · 원문 확인'

def _expired_deadline(text, today=None):
 """Flag explicit dated end-of-benefit claims, not every historical date."""
 today = today or date.today()
 # Only evaluate text that ties a date to a deadline/temporary expansion.
 if not re.search(r'한시|종료|만료|기한|까지|~', text):
  return False
 for m in re.finditer(r"(?<!\d)(?:['’]?(\d{2})|(20\d{2}))\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", text):
  short, full, mm, dd = m.groups()
  year = int(full) if full else (2000 + int(short))
  try:
   deadline = date(year, int(mm), int(dd))
  except ValueError:
   continue
  # A date alone does not prove expiry: require deadline nearby.
  nearby=text[max(0,m.start()-25):min(len(text),m.end()+12)]
  if re.search(r'한시|종료|만료|기한|까지|~', nearby) and deadline < today:
   return True
 return False


def _information_completeness_issues(text):
 """Reject incomplete/UI fragments. Never combine unrelated source fragments."""
 t=' '.join(str(text).split()).strip()
 issues=[]
 # LIFEMONEY_SENTENCE_QUALITY_V1: site controls and partial device steps are not copy.
 if re.search(r'관련\s*리소스|AI\s*기술을\s*사용하여\s*번역|AI\s*번역에는\s*오류|이\s*도움말\s*콘텐츠\s*및\s*정보|도움이\s*되었습니까|일반적인\s*고객센터\s*사용\s*환경',t):
  issues.append('관련 링크·번역 고지·사이트 안내 문구가 섞임')
 if re.search(r'기기\s*유형|iPhone\s+iPad\s+Mac|(?:정기\s*결제\s*취소\s+)?play\.google\.com에서\s*구독\s*취소하기\s*중요|^(?:구독|정기\s*결제)\s*취소(?:에\s*대해)?\s*알아보기\s+',t):
  issues.append('기기 선택 메뉴·제목과 본문이 혼합됨')
 first_step=bool(re.search(r'설정에서.{0,25}(?:이름|계정).{0,15}(?:탭|선택)',t))
 terminal=bool(re.search(r"(?:구독|정기\s*결제)\s*취소[’'\"」]?\s*(?:를|을)?\s*(?:탭|클릭|선택|누르)",t))
 google_first=bool(re.search(r'(?:Google\s*Play|play\.google\.com).{0,45}(?:이동|엽니다)',t))
 desktop_first=bool(re.search(r'(?:App\s*Store|Apple\s*(?:Music|TV)|iTunes).{0,55}(?:이름|계정|로그인).{0,30}(?:클릭|선택|로그인)',t))
 cancellation_context=bool(re.search(r'구독|정기\s*결제|취소하기',t))
 if cancellation_context and (first_step or google_first or desktop_first) and not terminal:
  issues.append('구독 취소 절차의 첫 단계만 있어 후속 단계가 누락됨')
 if re.search(r'(?:다음과|아래와)\s*같이\s*(?:처리|적용|계산|청구|진행)(?:됩니다|합니다)\s*[.。:：]?$',t):
  issues.append('다음 결과를 가리키는 도입 문장만 있고 실제 결과·조치가 누락됨')
 # Navigation headings are not user-facing actionable instructions.
 if (len(t)<=90 and re.search(r'(신청|조회|확인|안내|방법|절차|대상|서류|하기)\s*$',t)
     and not re.search(r'(합니다|됩니다|하세요|가능|필요|있습니다|없습니다|대상입니다|제출합니다|신청할 수|접수합니다|해당합니다)',t)):
  issues.append('메뉴명·제목만 있고 독립적인 실용 정보가 없음')
 # Conditional antecedents without a consequent cannot establish rules or entitlements.
 if re.search(r'(경우|때|경우에는|경우에)\s*[.。]?$',t) and not re.search(r'(경우.{2,}(합니다|됩니다|가능|필요|있습니다|대상))',t):
  issues.append('조건절만 있고 결과·조치가 누락됨')
 # A page's navigation/process labels and document column headings must not
 # become a single claim that invents which documents are required.
 mixed_docs=('제출하여야 하는 서류' in t and '제출하지 않아도 되는 서류' in t)
 mixed_ui=('프로세스' in t and ('사업소조회' in t or '참고자료' in t))
 if mixed_docs or mixed_ui:
  issues.append('서로 다른 화면 영역·서류 구분이 한 문장에 혼합됨')
 return issues


def _v7_risk_issues(text):
 """Block incomplete navigation fragments and undated benefit-change claims.

 These checks flag editorial risk, not whether a policy is current or false.
 """
 t=' '.join(str(text).split()).strip()
 issues=[]
 # A breadcrumb or partial process label cannot serve as a standalone instruction.
 # Keep full instructions with an explicit action verb and a completed sentence.
 nav=bool(re.search(r'(?:→|⇒|➜|＞|>)',t))
 completed=bool(re.search(r'(?:클릭|선택|입력|제출|신청|확인|문의)(?:하(?:세요|십시오|면)|합니다|할 수 있습니다|해야 합니다|해 주세요)',t))
 nav_ending=bool(re.search(r'(?:→|⇒|➜|＞|>)\s*(?:적용|신청|조회|확인|등록|제출|다음|완료)\s*$',t))
 if nav and (nav_ending or (len(t)<=85 and not completed and not re.search(r'[.!。]$',t))):
  issues.append('메뉴 이동·처리 단계 일부만 있어 신청 절차가 불완전함')
 # When benefit amounts are compared by an arrow, the date/period governing
 # the change must be explicit in the very same quoted phrase. A year alone
 # is not enough; do not infer which side applies today.
 currency_change=bool(re.search(r'\d[\d,]*\s*(?:원|만원|천원|%)',t) and re.search(r'(?:→|⇒|➜|에서\s+.{0,15}(?:로\s+|까지\s+)|(?:인상|인하|상향|하향|확대|변경))',t))
 has_change_date=bool(re.search(r'(?:20\d{2}|[’\']?\d{2})\s*[.\-/년]\s*\d{1,2}(?:\s*[.\-/월]\s*\d{1,2})?|\d{1,2}월\s*\d{1,2}일',t))
 if currency_change and not has_change_date:
  issues.append('금액·할인한도 변경에 대한 기준일·적용기간이 원문 후보에 없음')
 return issues


def _editorial_rejections(text, today=None):
 """Conservative exclusion; retained review gates continue to control publication."""
 t=' '.join(str(text).split())
 issues=_information_completeness_issues(t)
 issues.extend(_v7_risk_issues(t))
 if ('…' in t or '⋯' in t or re.search(r'[.．]{3,}', t) or re.search(r'[.．]{2,}\s*$',t)):
  issues.append('본문 끝이 생략되어 적용 조건이 불완전함')
 if t.endswith(('?', '？')) and not re.search(r'[.!。]\s+[^?？]+$',t):
  issues.append('질문·제목만 있고 실행 정보가 없음')
 if _expired_deadline(t,today):
  issues.append('원문에 과거 종료일이 명시된 한시 혜택 포함')
 return issues


def evaluate(text, parent, page, topic, context=""):
 # Context informs topic relevance only; it never substitutes for the cited literal quote.
 context = str(context)[:160]
 domains=topic_domains(topic)
 words=[w for w in re.findall(r'[가-힣a-zA-Z]{2,}',topic) if w not in STOP]
 hits=[w for w in words if w in text]
 compact=lambda s:re.sub(r'\s+','',s)
 domain_hit=any(any(compact(t) in compact(text) for t in DOMAINS[d]) for d in domains)
 context_domain_hit=any(any(compact(t) in compact(context) for t in DOMAINS[d]) for d in domains)
 relevance=min(100,30*len(hits)+(55 if domain_hit else 0))
 # Information about eligibility is relevant to electricity benefits even without the word '전기'.
 electricity_condition=('전기' in domains and bool(ELIGIBILITY.search(text)) and bool(BENEFIT.search(text)))
 if electricity_condition: relevance=max(relevance,65)
 # Accept a complete instruction beneath an explicitly related HTML heading only.
 # Generic UI copy without a named action/location is not enough.
 contextual_action=bool(domains and context_domain_hit and re.search(r"신청|문의|조회|확인",text)
                       and re.search(r"관리사무소|고객센터|한국전력|한전|홈페이지|신청서|제출서류|앱|메뉴",text))
 if contextual_action:relevance=max(relevance,55)
 # A fully quoted subscription condition need not contain a menu/location.
 subscription_condition=('구독' in domains and domain_hit
                         and bool(re.search(r'취소|해지|전환|청구|갱신|확인',text))
                         and bool(re.search(r'\d+\s*(?:시간|일|개월)|체험\s*기간|종료일|결제일',text)))
 actions=ACTION.findall(text)
 place=bool(PLACE.search(text)); specific=SPECIFIC.findall(text)
 action=min(100,25*bool(actions)+30*place+25*bool(re.search(r'입력|클릭|접속|설치|탭|선택|이동|확인하세요|확인해|비교해',text))+20*bool(specific))
 concreteness=min(100,35*place+20*len(set(specific))+25*bool(re.search('[‘「“\']',text)))
 # A named eligibility group is a concrete checklist fact even without UI menu clicks.
 if electricity_condition: concreteness=max(concreteness,45)
 if subscription_condition:
  action=max(action,65);concreteness=max(concreteness,45)
 evidence=100 if text in page and parent in page else 0
 reasons=_editorial_rejections(text)
 scope_reasons,priority=_subscription_scope(text,topic)
 reasons.extend(scope_reasons)
 if priority and domain_hit and not scope_reasons:
  relevance=max(relevance,85)
 if relevance<30:reasons.append('주제 직접 관련성 부족')
 if domains and not domain_hit and not hits and not electricity_condition and not contextual_action:reasons.append('주제 핵심어 없음')
 if '전기' in domains and re.search('재생에너지|태양광|설치 지원',text) and not re.search('재생에너지|태양광|설치',topic):
  reasons.append('일반 전기요금 주제와 설치지원 세부 주제가 다름')
 promo=bool(PROMO.search(text))
 if promo and not (place and re.search('입력|클릭|접속',text)):reasons.append('홍보·서비스 소개 중심')
 if (action<45 and not electricity_condition and not contextual_action) or (concreteness<20 and not contextual_action):reasons.append('실행 위치·입력 항목·조건 등 구체성 부족')
 if not evidence:reasons.append('원문 추적 불일치')
 checks=['추가 근거 필요: 현재 서비스 제공 여부·메뉴·최신성은 별도 확인']
 if _store_removal(text):checks.append('스토어에서 앱이 내려간 경우입니다. 기기에서 앱을 삭제하는 경우와 구분하세요.')
 if re.search('혜택|지원|할인|신청|환불',text):checks.append('추가 근거 필요: 정확한 자격·금액·신청 절차 전체는 이 발췌만으로 확정하지 않음')
 return {'scores':{'topic_relevance':relevance,'actionability':action,'specificity':concreteness,'evidence_fidelity':evidence},
 'ranking_score':round(.35*relevance+.30*action+.25*concreteness+.10*evidence),
 'relevance_evaluation':{'matched_terms':hits,'domain_match':domain_hit,'excluded_reasons':reasons,'method':'LOCAL_RULES_V7_EDITORIAL_RISK_NOT_FACT_VERIFICATION'},
 'additional_checks':checks,'key_fact':text,'action_guidance':text if actions else '추가 근거 필요: 실행 안내 없음',
 'heading':title_for(text,topic),'quality_review_required':True,'eligible':not reasons,
 'subscription_focus':subscription_focus(topic),'selection_priority':priority if not scope_reasons else 0}

def merge_candidates(candidates, limit=3):
 result=[]
 order=lambda c:(-c.get('selection_priority',0),-c['ranking_score'])
 for c in sorted(candidates,key=order):
  c=deepcopy(c);match=None;reason='';prefer_new=False
  for old in result:
   a,b=old['original'],c['original']
   # Do not merge procedures or platform-specific terms across their scopes.
   if (old.get('procedure_group') or c.get('procedure_group')) and (
       old.get('html_heading_context','') != c.get('html_heading_context','')
       or old.get('source_url') != c.get('source_url')):
    continue
   nums=lambda s:re.findall(r'\d+(?:[.,]\d+)*',s)
   # Never merge differing numeric claims or opposite instructions.
   if nums(a)!=nums(b):continue
   if bool(re.search('않|없|불가|제외|금지',a))!=bool(re.search('않|없|불가|제외|금지',b)):continue
   norm=lambda s:re.sub(r'\s+','',s)
   same_scope=(bool(c.get('source_url')) and c.get('source_url')==old.get('source_url')
               and c.get('source_snapshot_sha256')==old.get('source_snapshot_sha256')
               and c.get('html_heading_context','')==old.get('html_heading_context',''))
   if (c.get('subscription_focus') and old.get('subscription_focus') and same_scope
       and norm(a)!=norm(b) and (norm(a) in norm(b) or norm(b) in norm(a))):
    match=old;prefer_new=len(b)>len(a)
    reason='같은 원문에서 포함 관계인 발췌: 더 완전한 원문을 유지하고 짧은 발췌 출처도 보존'
    break
   sim=SequenceMatcher(None,norm(a),norm(b)).ratio()
   menus=lambda s:set(re.findall(r'[‘「“]([^’」”]{2,24})[’」”]',s))
   same_action=(bool(menus(a)) and menus(a)==menus(b)
                and set(ACTION.findall(a))==set(ACTION.findall(b))
                and set(SPECIFIC.findall(a))==set(SPECIFIC.findall(b)))
   if norm(a)==norm(b) or sim>=.82 or same_action:
    match=old;reason=('같은 원문 메뉴·행동·조건 항목, 수치·부정 표현 일치' if same_action else '동일 문장 또는 높은 문장 유사도(0.82 이상), 수치·부정 표현 일치');break
  if match:
   if prefer_new:
    c['merged_evidence'].extend(match['merged_evidence'])
    c['merge_reasons'].extend(match['merge_reasons']+[reason])
    result[result.index(match)]=c
   else:
    match['merged_evidence'].extend(c['merged_evidence'])
    match['merge_reasons'].append(reason)
  else:result.append(c)
 return sorted(result,key=order)[:limit]
