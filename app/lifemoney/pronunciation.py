"""Conservative Korean reading rules. Original text + offsets are preserved."""
import re
DIGITS='영일이삼사오육칠팔구'

def integer(n):
    n=int(n)
    if n==0:return '영'
    if n>=10**16:raise ValueError('음성 숫자는 16자리 미만으로 입력하세요.')
    result=''
    for divisor,unit in [(10**12,'조'),(10**8,'억'),(10**4,'만'),(1,'')]:
        part,n=divmod(n,divisor)
        if not part:continue
        group=''
        for d,u in [(1000,'천'),(100,'백'),(10,'십'),(1,'')]:
            q,part=divmod(part,d)
            if q:group+=('' if q==1 and d>1 else DIGITS[q])+u
        result+=('' if unit=='만' and group=='일' else group)+unit
    return result

def number(s):
    sign='마이너스 ' if s.startswith('-') else ''
    s=s.lstrip('-').replace(',','')
    if '.' in s:
        whole,frac=s.split('.')
        return sign+integer(whole)+'점'+''.join(DIGITS[int(c)] for c in frac)
    return sign+integer(s)

ABBREVIATIONS={'AI':'에이아이','API':'에이피아이','SNS':'에스엔에스','TTS':'티티에스','GDP':'지디피','ETF':'이티에프','KTX':'케이티엑스','PC':'피씨','URL':'유알엘','USD':'유에스디'}
UNITS={'%':'퍼센트','kg':'킬로그램','km':'킬로미터','cm':'센티미터','mm':'밀리미터','GB':'기가바이트','MB':'메가바이트','ml':'밀리리터','mL':'밀리리터','L':'리터','원':'원','만원':'만 원','억원':'억 원','년':'년','월':'월','일':'일','명':'명','개':'개','회':'회'}
PATTERN=re.compile(r'\d{4}-\d{1,2}-\d{1,2}|-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:만원|억원|kg|km|cm|mm|GB|MB|ml|mL|[%L원년월일명개회])|(?<![A-Za-z])(?:'+ '|'.join(ABBREVIATIONS)+r')(?![A-Za-z])')

def normalize(text):
    """Return speech text and map each spoken Python character to raw [start,end)."""
    output=[];mapping=[];pos=0
    for m in PATTERN.finditer(text):
        output.extend(text[pos:m.start()]);mapping.extend((i,i+1) for i in range(pos,m.start()))
        token=m.group()
        if token in ABBREVIATIONS:spoken=ABBREVIATIONS[token]
        elif re.fullmatch(r'\d{4}-\d{1,2}-\d{1,2}',token):
            import datetime
            y,mo,d=map(int,token.split('-'));datetime.date(y,mo,d)
            month={6:'유',10:'시'}.get(mo,integer(mo))
            spoken=f'{integer(y)}년 {month}월 {integer(d)}일'
        else:
            value,unit=re.fullmatch(r'(-?[\d,.]+)\s*(.+)',token).groups()
            reading=number(value)
            if unit=='월' and value.isdigit() and int(value) in (6,10):reading={6:'유',10:'시'}[int(value)]
            if unit in ('개','명') and value.isdigit() and 1<=int(value)<100:
                n=int(value);ones=['','한','두','세','네','다섯','여섯','일곱','여덟','아홉']
                tens=['','열','스물','서른','마흔','쉰','예순','일흔','여든','아흔']
                reading=('스무' if n==20 else tens[n//10]+ones[n%10])
            spoken=reading+' '+UNITS[unit]
        output.extend(spoken);mapping.extend([(m.start(),m.end())]*len(spoken));pos=m.end()
    output.extend(text[pos:]);mapping.extend((i,i+1) for i in range(pos,len(text)))
    return ''.join(output),mapping
