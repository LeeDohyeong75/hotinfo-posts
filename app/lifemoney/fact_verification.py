"""Fact Review Pilot 8: source-traceable evidence and bounded editing suggestions.

This is evidence retrieval, NOT semantic verification of truth or currency.
No paid API, AI model, auto-rewriting, account credentials, publishing, or background web search.
Only explicit user-triggered reads of supported public official HTTPS URLs.
Pilot 8 adds restricted paraphrase *candidates* and numeric typo *suggestions*; neither
may be interpreted as truth verification or silently applied to copy.
"""
from __future__ import annotations

from datetime import datetime, timezone
import ssl
import os
import subprocess
import tempfile
import shutil
from hashlib import sha256
from html.parser import HTMLParser
import ipaddress
import json
from pathlib import Path
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request, HTTPSHandler
import unicodedata

MAX_SOURCES = 5
MAX_BYTES = 600_000
# LIFEMONEY_GOOGLE_PLAY_READ_LIMIT_V1: bounded HTML, no extra requests.
GOOGLE_PLAY_MAX_BYTES = 4_000_000
ALLOW_EXACT = ('korea.kr', 'gov.kr', 'bok.or.kr', 'fss.or.kr', 'kosis.kr',
               'smartchoice.or.kr', 'support.google.com', 'support.apple.com',
               'kepco.co.kr')
ALLOW_SUFFIXES = ('.go.kr',)
NUMERIC = re.compile(r'(?<![\w])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:억\s*원|만\s*원|천\s*원|원|건|명|개|개월|년|월|일|분기|%|회|배|km|kg|시간|세|가구|곳)?')

class EvidenceError(ValueError):
    pass

def _source_byte_limit(url: str) -> int:
    """Only Google Play answer pages receive the larger HTML allowance."""
    parts = urlsplit(url)
    if ((parts.hostname or '').lower().rstrip('.') == 'support.google.com'
            and parts.path.startswith('/googleplay/answer/')):
        return GOOGLE_PLAY_MAX_BYTES
    return MAX_BYTES


def _source_size_error(limit: int) -> EvidenceError:
    return EvidenceError(f'원문 크기가 {limit // 1000:,}KB 제한을 초과했습니다. '
                         '브라우저에서 필요한 본문을 복사해 원문 붙여넣기를 이용하세요.')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise EvidenceError('리다이렉트가 발생했습니다. 최종 공식 HTTPS 주소를 직접 입력해 주세요.')

class _TextOnly(HTMLParser):
    """Legacy flattened body plus opt-in structural blocks, from the same HTML."""
    _BOUNDARY = frozenset(('p','div','li','tr','br','h1','h2','h3','h4','td','th','section','article','ul','ol','dl','dt','dd'))
    _IGNORED = frozenset(('script','style','svg','noscript','template'))
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip=0
        self.chunks=[]
        self.structured=[]
    def _boundary(self):
        if not self.skip:
            self.chunks.append(' ')
            self.structured.append('\n')
    def handle_starttag(self, tag, attrs):
        if tag in self._IGNORED:
            self.skip+=1
        if tag in self._BOUNDARY:
            self._boundary()
    def handle_endtag(self, tag):
        if tag in self._BOUNDARY:
            self._boundary()
        if tag in self._IGNORED and self.skip:
            self.skip-=1
    def handle_data(self,data):
        if not self.skip:
            self.chunks.append(data)
            self.structured.append(data)
    def text(self):
        return ' '.join(' '.join(self.chunks).split())
    def structured_blocks(self):
        """Preserve observable HTML boundaries; never infer missing text."""
        blocks=[' '.join(x.split()) for x in ''.join(self.structured).split('\n')]
        return [x for x in blocks if x][:3000]


def _host_ok(host: str) -> bool:
    return host in ALLOW_EXACT or any(host.endswith(end) for end in ALLOW_SUFFIXES) or any(host.endswith('.'+d) for d in ALLOW_EXACT)


def validated_url(url: str, resolve_dns: bool=True) -> str:
    """Restrict to public official hosts; reject private, authenticated, or non-443 endpoints."""
    u=urlsplit(url.strip())
    if u.scheme != 'https' or not u.hostname or u.username or u.password or u.port not in (None,443):
        raise EvidenceError('공식기관 HTTPS URL만 허용합니다(로그인·비표준 포트·HTTP 불가).')
    host=u.hostname.lower().rstrip('.')
    if not _host_ok(host) or host.endswith('..'):
        raise EvidenceError('.go.kr 및 지정 공식기관 도메인(한국전력 kepco.co.kr 포함)만 조회합니다.')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise EvidenceError('IP 주소를 직접 입력할 수 없습니다.')
    if resolve_dns:
        try:
            addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        except OSError as exc:
            raise EvidenceError('공식 도메인 DNS를 확인하지 못했습니다.') from exc
        if not addresses:
            raise EvidenceError('도메인 주소를 확인하지 못했습니다.')
        for item in addresses:
            ip=ipaddress.ip_address(item[4][0])
            if not ip.is_global:
                raise EvidenceError('사설·내부 네트워크 주소는 조회하지 않습니다.')
    # Remove fragment; preserve exact URL path/query for provenance.
    return u._replace(fragment='').geturl()


def _network_failure_reason(exc: Exception) -> str:
    """Give a useful, non-secret connection diagnosis; never suggest disabling TLS."""
    if isinstance(exc, HTTPError):
        if exc.code in (403, 406):
            return f'HTTP {exc.code}: 사이트가 프로그램의 자동 접속을 제한했을 수 있습니다.'
        if exc.code == 429:
            return 'HTTP 429: 사이트 요청 제한 상태입니다.'
        if 500 <= exc.code < 600:
            return f'HTTP {exc.code}: 공식 사이트 서버 오류입니다.'
        return f'HTTP {exc.code}: 서버가 요청을 거절했습니다.'
    detail = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(detail, (TimeoutError, socket.timeout)) or 'timed out' in str(detail).lower():
        return '연결 시간 초과: 사이트 응답이 제한 시간 안에 오지 않았습니다.'
    if isinstance(detail, (ssl.SSLError, ssl.CertificateError)):
        return 'HTTPS 인증서 확인 실패: 컴퓨터의 날짜·보안 설정이나 프록시를 확인하세요. 인증서 검사는 끄지 마세요.'
    if isinstance(detail, socket.gaierror):
        return 'DNS 주소 조회 실패: 네트워크 또는 DNS 설정을 확인하세요.'
    if isinstance(detail, ConnectionRefusedError):
        return '연결 거부: 사이트 또는 네트워크 접속 제한일 수 있습니다.'
    return f'네트워크 연결 오류({type(detail).__name__}): 크롬에서 열리면 아래 수동 원문 입력을 이용하세요.'


def _windows_curl_fetch(url: str) -> tuple[bytes, str, str]:
    """Windows Schannel fallback only; pinned public DNS, no redirect/proxy/TLS bypass."""
    if os.name != 'nt':
        raise EvidenceError('Windows 대체 HTTPS 수집은 Windows에서만 지원됩니다.')
    validated_url(url, resolve_dns=True)
    max_bytes = _source_byte_limit(url)
    host = urlsplit(url).hostname
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(item[4][0] for item in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise EvidenceError('공식 호스트의 공인 IP를 확인하지 못했습니다.')
    exe = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'curl.exe'
    if not exe.is_file():
        raise EvidenceError('Windows 기본 curl.exe를 찾을 수 없습니다.')
    version = subprocess.run([str(exe), '-V'], capture_output=True, timeout=5, check=False)
    if version.returncode != 0 or b'Schannel' not in version.stdout:
        raise EvidenceError('Windows Schannel curl이 아니라 대체 수집을 중단합니다.')
    with tempfile.TemporaryDirectory(prefix='lifemoney_https_') as tmp:
        body_path = Path(tmp) / 'page.html'
        head_path = Path(tmp) / 'headers.txt'
        # --resolve pins the checked public IP, --noproxy prevents proxy redirection.
        # No -L: HTTP 3xx responses fail closed. Never use -k or insecure TLS settings.
        ip = next((i for i in ips if ':' not in i), ips[0])
        address = f'[{ip}]' if ':' in ip else ip
        argv = [str(exe), '--silent', '--show-error', '--http1.1',
                '--proto', '=https', '--noproxy', '*', '--max-time', '20',
                '--connect-timeout', '10', '--max-filesize', str(max_bytes),
                '--resolve', f'{host}:443:{address}', '--dump-header', str(head_path),
                '--output', str(body_path), '--write-out', '%{http_code}', url]
        try:
            result = subprocess.run(argv, capture_output=True, timeout=25, check=False)
        except subprocess.TimeoutExpired as exc:
            raise EvidenceError('Windows HTTPS 대체 연결 시간 초과') from exc
        if result.returncode == 63:
            raise _source_size_error(max_bytes)
        if result.returncode != 0:
            raise EvidenceError(f'Windows HTTPS 대체 접속 실패(curl 종료 코드 {result.returncode})')
        if result.stdout.strip() != b'200':
            raise EvidenceError('대체 접속의 HTTP 응답이 200이 아닙니다(리다이렉트 포함).')
        if not body_path.exists():
            raise EvidenceError('원문 다운로드 파일이 없습니다.')
        if body_path.stat().st_size > max_bytes:
            raise _source_size_error(max_bytes)
        raw = body_path.read_bytes()
        # Header is server-controlled: only MIME and charset are used, never executed.
        headers = head_path.read_bytes().decode('iso-8859-1', errors='replace')
        match = re.search(r'(?im)^content-type:\s*([^\r\n]+)', headers)
        if not match:
            raise EvidenceError('응답의 Content-Type을 확인하지 못했습니다.')
        content = match.group(1)
        mime = content.split(';', 1)[0].strip().lower()
        if mime not in ('text/html', 'text/plain', 'application/xhtml+xml'):
            raise EvidenceError('HTML/텍스트 원문이 아닌 응답은 허용하지 않습니다.')
        charset = re.search(r'(?i)charset\s*=\s*[\"\']?([a-zA-Z0-9_\-]+)', content)
        encoding = charset.group(1) if charset else 'utf-8'
        return raw, mime, encoding


def fetch_official_page(url: str) -> dict:
    """One user-approved public official HTTPS HTML read, without redirect or TLS bypass.

    Pilot 15: honor desktop system proxy, provide common browser request headers,
    and keep a bounded timeout. If refused, the UI offers explicit manual copy.
    """
    validated_url(url)
    max_bytes = _source_byte_limit(url)
    # Desktop browser often uses a system HTTPS proxy unavailable with ProxyHandler({}).
    # Validation checks the official public destination before any request.
    # Prefer Windows OS certificate chain when truststore is available.
    # No verification bypass: if unavailable, default Python TLS remains enabled.
    try:
        import truststore
        tls_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        tls_context = ssl.create_default_context()
    opener=build_opener(ProxyHandler(), HTTPSHandler(context=tls_context), _NoRedirect())
    request=Request(url,headers={
        'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept':'text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5',
        'Accept-Language':'ko-KR,ko;q=0.9,en;q=0.6',
        'Cache-Control':'no-cache',
    })
    method = 'ONLINE_HTTPS_FETCH'
    try:
        with opener.open(request, timeout=18) as response:
            content_type=response.headers.get_content_type().lower()
            if content_type not in ('text/html','text/plain','application/xhtml+xml'):
                raise EvidenceError('이 주소는 HTML/텍스트 원문이 아닙니다(PDF/첨부파일은 현재 미지원).')
            raw=response.read(max_bytes+1)
            if len(raw)>max_bytes:
                raise _source_size_error(max_bytes)
            encoding=response.headers.get_content_charset() or 'utf-8'
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        detail = exc.reason if isinstance(exc, URLError) else exc
        # Only the documented TLS handshake incompatibility triggers Schannel fallback.
        is_handshake = isinstance(detail, ssl.SSLError) and ('handshake failure' in str(detail).lower() or 'handshake_failure' in str(detail).lower())
        if not is_handshake:
            raise EvidenceError('원문을 열지 못했습니다: '+_network_failure_reason(exc)
                                +' 크롬에서 원문이 열리면 「크롬 원문 붙여넣기」를 선택하세요.') from exc
        try:
            raw, content_type, encoding = _windows_curl_fetch(url)
            method = 'WINDOWS_SCHANNEL_HTTPS_FETCH'
        except EvidenceError as fallback_exc:
            raise EvidenceError('Python TLS 협상 실패, Windows 보안 연결 재시도 실패: '+str(fallback_exc)
                                +' 크롬 원문 붙여넣기를 이용하세요.') from fallback_exc
    try:
        page=raw.decode(encoding, errors='replace')
    except LookupError:
        page=raw.decode('utf-8', errors='replace')
    if content_type=='text/plain':
        text=' '.join(page.split())
        structured_blocks=[x.strip() for x in page.splitlines() if x.strip()][:3000]
    else:
        parser=_TextOnly(); parser.feed(page); text=parser.text()
        structured_blocks=parser.structured_blocks()
    if len(text)<50:
        raise EvidenceError('원문 텍스트가 거의 없습니다. JS 기반 사이트 또는 접근 제한일 수 있습니다. 「크롬 원문 붙여넣기」를 이용하세요.')
    return {'url':url, 'retrieved_at':datetime.now(timezone.utc).isoformat(),
            'text':text, 'structured_blocks':structured_blocks,
            'sha256':sha256(raw).hexdigest(), 'content_type':content_type,
            'source_method':method}


def build_manual_source_snapshot(url: str, pasted_text: str) -> dict:
    """User supplied browser text, NOT authenticated or live-fetched evidence."""
    validated_url(url, resolve_dns=False)
    if not isinstance(pasted_text, str):
        raise EvidenceError('수동 원문 텍스트를 입력해 주세요.')
    text='\n'.join(' '.join(line.split()) for line in pasted_text.splitlines() if line.strip())
    if len(text)<200:
        raise EvidenceError('원문이 너무 짧습니다. 크롬에서 기사 본문 전체를 복사해 붙여넣어 주세요(최소 200자).')
    if len(text)>120_000:
        raise EvidenceError('붙여넣은 글이 120,000자를 초과했습니다. 기사 본문만 복사해 주세요.')
    return {'url':url,'retrieved_at':datetime.now(timezone.utc).isoformat(),
            'text':text,'sha256':sha256(text.encode('utf-8')).hexdigest(),
            'content_type':'text/plain', 'source_method':'USER_BROWSER_PASTE_UNVERIFIED'}


def _normal(s: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC',str(s)).casefold().split())

def _numbers(text: str) -> list[str]:
    return [re.sub(r'\s+','',m.group(0)) for m in NUMERIC.finditer(_normal(text))]



# Conservative, deterministic context grouping. This is not semantic truth verification.
COMMON_WORDS={
    '해당','이번','관련','최근','동안','먼저','사항','내용','경우','통해','대한','위해',
    '기준','정보','확인','안내','있습니다','합니다','하세요','됩니다','있는','없는','것은',
    '사용','이용','오늘','실제','진행','총액','합계','발표','결과','신청자','서비스',
    '년부터','년까지','분기까지','개월부터','개월까지','건입니다','만원입니다','원입니다',
    '부터','까지','입니다','있음','받습니다','드립니다','되었습니다',
}
CONDITION_MARKERS=('이상','이하','미만','초과','최대','최소','이전','이후','전환','제외',
                   '무료','유료','자동','필수','모든','전체','한정','대상','가능','불가')


def _numeric_items(s:str)->list[dict]:
    '''Keep exact number and unit together; 151건 and 151원 are different.''' 
    result=[]
    for m in NUMERIC.finditer(_normal(s)):
        raw=re.sub(r'\s+', '',m.group(0))
        found=re.match(r'(\d[\d,.]*)(.*)',raw)
        if not found:continue
        value=found.group(1).replace(',','')
        if '.' in value:
            try:value=('%f'%float(value)).rstrip('0').rstrip('.')
            except ValueError: pass
        result.append({'token':value+found.group(2),'value':value,'unit':found.group(2),
                       'start':m.start(),'end':m.end()})
    return result


def _significant_terms(s:str)->set[str]:
    # Basic lexical signal only. It does NOT detect synonyms or entailment.
    words=re.findall(r'[가-힣]{2,}',_normal(s))
    result=set()
    for w in words:
        w=re.sub(r'(으로부터|에서부터|까지는|에게는|에서는|으로는|의|을|를|은|는|이|가|에|도|과|와|만)$','',w)
        if len(w)>=2 and w not in COMMON_WORDS and not w.isnumeric():result.add(w)
    return result


def _context_windows(text:str, needed:list[dict], radius:int=185)->list[str]:
    # Match only within one source sentence, not across unrelated claims.
    norm=_normal(text)
    if not needed:return []
    anchor=needed[-1]['token']
    windows=[]
    for sentence in re.split(r'(?<=[.!?。])\s+',norm):
        if anchor not in [n['token'] for n in _numeric_items(sentence)]:continue
        # A very long unpunctuated page must not become one enormous proof context.
        if len(sentence)<=470:
            snippets=[sentence]
        else:
            snippets=[]
            for n in _numeric_items(sentence):
                if n['token']==anchor:
                    snippets.append(sentence[max(0,n['start']-radius):min(len(sentence),n['end']+radius)])
        for snippet in snippets:
            if snippet not in windows:windows.append(snippet)
        if len(windows)>=40:break
    return windows


def _context_evidence(claim:str, sources:list[dict])->dict:
    '''Fail-closed numeric adjacency + conservative topic/condition checks.

    A matching number on another page/paragraph does not support a claim.
    The result is review evidence, NOT factual truth, and no automatic publishing.
    '''
    needed=_numeric_items(claim)
    if not needed:return {'status':'NOT_APPLICABLE','context_matches':[], 'condition_gaps':[]}
    req=[item['token'] for item in needed]
    claim_terms=_significant_terms(re.sub(NUMERIC,' ',claim))
    explicit_cond=[c for c in CONDITION_MARKERS if c in claim]
    matches=[];weak=[]
    for source in sources:
        for window in _context_windows(source['_text'],needed):
            present=[x['token'] for x in _numeric_items(window)]
            missing=sorted(set(req)-set(present))
            if missing:continue
            matched_terms=sorted({term for term in claim_terms if term in window})
            # Prefer at least two distinctive topical terms. A bare claim with 1 term
            # needs that term. Zero topical terms cannot be taken as reliable evidence.
            min_terms=min(2,len(claim_terms)) if claim_terms else 1
            gaps=[cond for cond in explicit_cond if cond not in window]
            record={'url':source['url'],'excerpt':window[:420],
                    'numeric_tokens':list(dict.fromkeys(req)), 'matched_topics':matched_terms,
                    'condition_gaps':gaps}
            if len(matched_terms)<min_terms or gaps:
                weak.append(record)
            else:
                matches.append(record)
    if matches:return {'status':'CONTEXT_CANDIDATE_REVIEW_REQUIRED',
                       'context_matches':matches[:5], 'condition_gaps':[]}
    return {'status':'NUMERIC_CONTEXT_NOT_SUPPORTED',
            'context_matches':weak[:3],
            'condition_gaps':sorted({g for w in weak for g in w['condition_gaps']})}


def fingerprint(topic, detail_text: str='') -> str:
    content={'title':topic.title, 'points':topic.points[:3],
             'details':[t.strip() for t in detail_text.splitlines() if t.strip()],
             'sources':topic.sources}
    return sha256(json.dumps(content,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()


def compare_sources(topic, detail_text: str='', fetcher=fetch_official_page) -> dict:
    """Return a transparent source-vs-copy evidence report (never auto fact PASS).

    Numerical claims require plausible *nearby* numeric and lexical context.
    An exact quote is still REVIEW_REQUIRED (never factual PASS).
    Errors and unsupported URLs fail closed, without displaying invented evidence.
    """
    urls=list(dict.fromkeys(url.strip() for url in topic.sources if url.strip()))
    claims=[('핵심 '+str(i),str(p).strip()) for i,p in enumerate(topic.points[:3],1) if str(p).strip()]
    claims.extend(('추가 '+str(i),line.strip()) for i,line in enumerate(detail_text.splitlines(),1) if line.strip())
    if re.search(r'\d',topic.title):
        claims.insert(0,('제목',topic.title.strip()))
    sources=[]
    attempts=0
    for i,url in enumerate(urls[:MAX_SOURCES]):
        try:
            # Always validate before any caller-supplied fetcher; mock fetchers in tests cannot bypass host allowlist.
            validated_url(url,resolve_dns=(fetcher is fetch_official_page))
            attempts+=1
            fetched=fetcher(url)
            text=str(fetched['text'])
            sources.append({'url':url,'status':'RETRIEVED','retrieved_at':fetched.get('retrieved_at'),
                            'sha256':fetched.get('sha256'),'content_type':fetched.get('content_type'),
                            '_text':text})
        except (EvidenceError,ValueError,KeyError) as exc:
            sources.append({'url':url,'status':'ERROR','reason':str(exc)})
        except Exception as exc:
            # Never turn unexpected network/parser problems into successful checks.
            sources.append({'url':url,'status':'ERROR','reason':'원문 읽기 실패: '+type(exc).__name__})
    retrieved=[s for s in sources if s['status']=='RETRIEVED']
    from .semantic_review import candidate as paraphrase_candidate, suggest_single_numeric_typo
    result=[]
    for location,claim in claims:
        normalized=_normal(claim)
        nums=_numbers(claim)
        matches=[s['url'] for s in retrieved if len(normalized)>=12 and normalized in _normal(s['_text'])]
        evidence=[]
        for source in retrieved:
            page=_normal(source['_text'])
            at=page.find(normalized) if len(normalized)>=12 else -1
            if at>=0:
                excerpt=page[max(0,at-80):min(len(page),at+len(normalized)+80)]
                evidence.append({'url':source['url'],'excerpt':excerpt})
        numeric_found=[s['url'] for s in retrieved if nums and all(n in _numbers(s['_text']) for n in nums)]
        context=_context_evidence(claim,retrieved) if nums else {'status':'NOT_APPLICABLE','context_matches':[],'condition_gaps':[]}
        paraphrase=paraphrase_candidate(claim,retrieved) if (retrieved and not nums and not matches) else None
        suggestion=suggest_single_numeric_typo(claim,retrieved) if (retrieved and nums and not matches) else None
        if not retrieved:
            state='BLOCK';reason='확인 가능한 공식 원문이 없습니다.'
        elif matches:
            state='TEXT_MATCH_REVIEW_REQUIRED';reason='공식 원문과 문구가 일치합니다. 숫자·적용대상·기준일의 사실 검증을 의미하지 않습니다.'
        elif nums and context['status']=='CONTEXT_CANDIDATE_REVIEW_REQUIRED':
            state='CONTEXT_CANDIDATE_REVIEW_REQUIRED'
            reason='숫자·단위가 가까운 원문 문맥에 함께 있고 관련 표현도 확인됐습니다. 실제 의미·기간·적용 조건은 사람이 확인해야 합니다.'
        elif nums:
            state='BLOCK'
            reason='숫자가 다른 문단에만 있거나 기간·대상·조건의 문맥을 연결하지 못했습니다. 게시 보류가 필요합니다.'
        elif paraphrase:
            state='PARAPHRASE_CANDIDATE_REVIEW_REQUIRED'
            reason='표현이 다른 공식 원문 후보를 찾았습니다. 뜻·조건·최신성을 사람이 대조해야 합니다.'
        else:
            state='WARN';reason='동일한 문장을 찾지 못했습니다. 의미가 같은 설명인지 사람의 확인이 필요합니다.'
        result.append({'location':location,'claim':claim,'status':state,'reason':reason,
                       'matching_source_urls':matches,'evidence_excerpts':evidence,
                       'numeric_source_urls':numeric_found,'numbers':nums,
                       'numeric_context_status':context['status'],
                       'numeric_context_excerpts':context['context_matches'],
                       'condition_gaps':context['condition_gaps'],
                       'paraphrase_candidate':paraphrase,
                       'correction_suggestion':suggestion})
    if not urls:
        overall='BLOCK';notes=['근거 URL이 없습니다. URL 없는 주장을 게시하지 마세요.']
    elif len(urls)>MAX_SOURCES:
        overall='BLOCK';notes=[f'공식 근거는 한 번에 최대 {MAX_SOURCES}개만 확인할 수 있습니다.']
    else:
        overall='BLOCK' if any(s['status']=='ERROR' for s in sources) or any(r['status']=='BLOCK' for r in result) else 'REVIEW_REQUIRED'
        notes=[]
    return {'version':'fact_review_pilot8_v1','result':overall,
            'input_fingerprint':fingerprint(topic,detail_text),
            'checked_at':datetime.now(timezone.utc).isoformat(),
            'source_count':len(urls),'sources':[{k:v for k,v in s.items() if k!='_text'} for s in sources],
            'claims':result,'notes':notes,
            'external_public_page_requests':attempts,
            'paid_api_calls':0,'automatic_fact_verification':False,
            'semantic_entailment_verified':False,'publication_approved':False,
            'context_matching_is_heuristic':True,'automatic_correction':False,
            'suggestions_require_human_review':True,
            'restricted_paraphrase_matching':True,
            'freshness_and_eligibility_verified':False,
            'user_review_checklist':['각 주장에 연결된 공식 원문의 문맥 확인',
              '정책·요금·혜택의 기준일 및 대상자·예외·만료일 확인',
              '같은 숫자가 다른 항목·연도·기간에 적용된 것은 아닌지 원문 확인',
              '기준 기간·대상자·예외·조건·부정표현을 원문과 대조',
              '교정 초안은 출처와 대조하고 사람이 승인한 뒤 재검증',
              '게시 전 사람이 마지막 승인(자동 발행 없음)']}


def attach_report(folder:Path, report:dict, topic, detail_text:str='') -> Path:
    """Safely persist only matching evidence in a generated job, always keep publish_ready=False."""
    if report.get('input_fingerprint')!=fingerprint(topic,detail_text):
        raise EvidenceError('내용이 변경돼 근거 대조 기록이 더 이상 유효하지 않습니다. 다시 대조해 주세요.')
    out=Path(folder)
    meta_file=out/'carousel_metadata.json'
    meta=json.loads(meta_file.read_text(encoding='utf-8'))
    dst=out/'fact_evidence_report.json';tmp=dst.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(dst)
    meta.setdefault('verification',{})['evidence_report']='fact_evidence_report.json'
    meta['verification']['evidence_result']=report['result']
    meta['verification']['automated_fact_check']=False
    meta['verification']['manual_approval']=False
    meta['publish_ready']=False
    mtmp=meta_file.with_suffix('.json.tmp')
    mtmp.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8');mtmp.replace(meta_file)
    return dst
