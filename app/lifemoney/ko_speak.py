"""숫자·날짜·단위를 한국어 뉴스 읽기로 바꿉니다 (음성 합성 전용, 자막에는 쓰지 않음)."""
import re

_D='영일이삼사오육칠팔구'
_NATIVE=['','한','두','세','네','다섯','여섯','일곱','여덟','아홉','열','열한','열두']

def sino(n:int)->str:
    if n==0:return '영'
    def four(x,drop_one_thousand=True):
        out=''
        for val,unit in ((1000,'천'),(100,'백'),(10,'십')):
            d=x//val;x%=val
            if d:out+=('' if d==1 else _D[d])+unit
        if x:out+=_D[x]
        return out
    parts=[]
    eok,rest=divmod(n,10**8);man,one=divmod(rest,10**4)
    if eok:parts.append(four(eok)+'억')
    if man:parts.append(('' if man==1 and not eok else four(man))+'만')
    if one:parts.append(four(one))
    return ' '.join(parts) if len(parts)>1 else parts[0]

def _digits(s:str)->str:
    return ' '.join(_D[int(c)] for c in s if c.isdigit())

_SUFFIX_NATIVE=('시간','개','명','곳','번','가지','자녀')
_SPACED=('원','시간','개월','개','명','곳','번','가지','세','주','자녀','배','회','차','분','초','대','건','가구','위')
_MONTH={6:'유',10:'시'}
_UNITS={'천':10**3,'백':10**2,'만':10**4,'억':10**8}

def _read_number(text:str,i:int):
    """text[i]에서 시작하는 숫자 구문을 읽어 (정수 또는 소수 문자열, 다음 위치)를 돌려줍니다."""
    m=re.compile(r'\d[\d,]*(?:\.\d+)?').match(text,i)
    raw=m.group(0);j=m.end()
    if '.' in raw:return raw,j,True
    total=0;cur=int(raw.replace(',',''));had_unit=False;pending=cur
    # 같은 숫자 구문에 이어지는 단위(천, 백, 만, 억)
    while True:
        k=j
        if k<len(text) and text[k] in _UNITS:
            u=text[k];j=k+1;had_unit=True
            if u in '천백':pending*=_UNITS[u]
            else:
                total+=pending*_UNITS[u];pending=0
            continue
        # 단위가 있었고 공백 뒤 또 숫자가 이어지면 같은 금액으로 합칩니다 (예: 5만 3천, 223만 6300)
        m2=re.compile(r'\s?(\d[\d,]*)').match(text,k)
        if had_unit and m2 and not re.compile(r'\s?\d[\d,]*\s*[월일년시%.]').match(text,k):
            total+=pending;pending=int(m2.group(1).replace(',',''));j=m2.end();continue
        break
    total+=pending
    return total,j,False

def speak(text:str)->str:
    s=text
    s=re.sub(r'(\d)\s*~\s*(\d)\s*시간',lambda m:_NATIVE[int(m.group(1))]+_NATIVE[int(m.group(2))]+' 시간' if int(m.group(1))<=4 and int(m.group(2))<=4 else m.group(0),s)
    s=s.replace('※','').replace('→',', ').replace('·',' ').replace('/',', ').replace('(',', ').replace(')',', ')
    s=re.sub(r'\s*~\s*',', ',s)
    out='';i=0
    while i<len(s):
        if s[i].isdigit():
            val,j,is_dec=_read_number(s,i)
            rest=s[j:]
            if is_dec:
                a,b=val.split('.')
                body=sino(int(a.replace(',','')))+' 점 '+_digits(b)
            else:
                body=sino(val)
            suffix=''
            if rest.startswith('%'):suffix=' 퍼센트';j+=1
            elif rest.startswith('월') and not is_dec and 1<=val<=12:
                body=_MONTH.get(val,sino(val))+'월';j+=1;suffix=''
                out+=body;i=j;continue
            elif rest.startswith('일') and not is_dec and 1<=val<=31 and not rest.startswith(('일괄','일반','일자리')):
                body=sino(val)+'일';j+=1;out+=body;i=j;continue
            elif rest.startswith('년'):
                body=sino(val)+'년';j+=1;out+=body;i=j;continue
            else:
                for suf in _SUFFIX_NATIVE:
                    if rest.startswith(suf) and not rest.startswith('개월') and not is_dec and 1<=val<=12:
                        body=_NATIVE[val];break
            out+=body+(suffix if suffix else (' ' if rest.startswith(_SPACED) else ''))
            i=j
        else:
            out+=s[i];i+=1
    return re.sub(r'\s+',' ',out).replace(' ,',',').replace(',,',',').strip(' ,')
