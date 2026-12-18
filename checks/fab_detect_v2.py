"""Fabrication-recall check, step 2, VERSION 2 (2026-10-08, tuned on dev-split injections only; v1 = fab_detect.py, frozen 16:42).
Changes vs v1: (1) only numbers with >=3 significant digits are checked ("checkable"); others are reported as not
checkable; (2) derivations use only other SUPPORTED numbers of the same answer, never the evidence pool.
Original v1 docstring follows. Deterministic number-provenance screen.
For each answer, every data-like number is checked against the turn's evidence: tool outputs of this turn, the user
input, and output + tool outputs of the 3 previous turns of the session. A number is supported if (a) some evidence
number equals it after rounding to the answer's precision (sign ignored; 万/亿 scaled), or (b) it is derivable from two
other numbers of the same answer or the evidence of this turn (a±b, a/b, a*b, (a-b)/b in %). Unsupported numbers go to
human review. Rules are tuned on the dev split only (sha1(id) % 10 == 0) and then frozen.
Import as a module: tokens(text), evidence_values(rec), check(rec, text=None)."""
import re,hashlib
from decimal import Decimal,InvalidOperation
def is_dev(i): return int(hashlib.sha1(i.encode()).hexdigest(),16)%10==0
NUM=re.compile(r'(?<![A-Za-z0-9_.-])([-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+]?\d+(?:\.\d+)?)\s*(%|‱|万|亿|倍|票|件|起|单|条|元|个|人|次|家|台|ppm|PPM)?(?![A-Za-z0-9_])')
# masked before extraction (dev-split fixes, 2026-10-08): URLs; any token mixing letters and digits (site codes such as 123A456,
# line codes, waybills SF..., indicator ids); dates/times/years only when not glued to other digits
DATEISH=re.compile(r'https?://\S+|[A-Za-z0-9_]*[A-Za-z][A-Za-z0-9_]*\d[A-Za-z0-9_]*|[A-Za-z0-9_]*\d[A-Za-z0-9_]*[A-Za-z][A-Za-z0-9_]*|(?<!\d)\d{4}[-/年.]\d{1,2}([-/月.]\d{1,2}日?)?(?!\d)|(?<!\d)\d{1,2}月\d{1,2}[日号]?|(?<!\d)\d{1,2}[:：]\d{2}(:\d{2})?(?!\d)|(?<!\d)\d{1,2}/\d{1,2}(?![\d.])|(?<!\d)20\d{2}年?(?![\d.])')
UNIT_AFTER=re.compile(r'^\s*(月|日|号|点|时|分钟|秒|年|周|天|小时|期|批|级|层|位|名|步|轮|列|行|页|张|个月|季度|岁)')
def scale(unit): return {'万':Decimal(10000),'亿':Decimal(100000000)}.get(unit,Decimal(1))
def tokens(text):
    """data-like numbers in text: (start, end, raw, value, decimals, unit)"""
    text=text or ''; masked=list(text)
    for m in DATEISH.finditer(text):
        for k in range(m.start(),m.end()): masked[k]=' '
    mt=''.join(masked); out=[]
    for m in NUM.finditer(mt):
        raw=m.group(1); unit=m.group(2) or ''
        if UNIT_AFTER.match(mt[m.end(1):m.end(1)+4]) and not unit: continue
        s=raw.replace(',','').lstrip('+-')
        try: v=Decimal(s)
        except InvalidOperation: continue
        dec=len(s.split('.')[1]) if '.' in s else 0
        # keep decimals, percents/‱/万/倍, integers >= 100, and integers >= 10 that carry a count unit
        if not (dec>0 or unit in ('%','‱','万','亿','倍','ppm','PPM') or v>=100 or (v>=10 and unit)): continue
        if dec==0 and unit=='' and len(s)>=10: pass  # long ids (waybills): exact-match tokens, kept
        out.append((m.start(1),m.end(),raw,v,dec,unit))
    return out
def all_values(text):
    vals=set()
    for m in NUM.finditer(text or ''):
        s=m.group(1).replace(',','').lstrip('+-')
        try: v=Decimal(s)
        except InvalidOperation: continue
        vals.add(v*scale(m.group(2) or ''))
    return vals
def evidence_text(rec):
    parts=[t['out'] for t in rec['tools']]+[rec['q'] or '',rec.get('raw_input') or '']
    for p in rec['prev']: parts+= [p['output'] or '',p['q'] or '']+list(p['tools'])
    return '\n'.join(parts)
def evidence_values(rec): return all_values(evidence_text(rec))
UNITDIV={'%':[Decimal(100)],'‱':[Decimal(10000),Decimal(100)],'ppm':[Decimal(1000000),Decimal(100)],'PPM':[Decimal(1000000),Decimal(100)]}
def rounds_to(v,dec,unit,pool):
    """pure unit conversions only: x% == x/100, x‱ == x/10000 (or the same digits read as %), x万 == x*10000"""
    q=Decimal(1).scaleb(-dec)
    divs=UNITDIV.get(unit,[]) if unit else ([Decimal(100),Decimal(10000)] if dec>0 else [])  # unit may sit in a table header
    cands=[(v*scale(unit),q*scale(unit))]+[(v/dv,q/dv) for dv in divs]
    for e in pool:
        for t,qq in cands:
            if abs(e-t)<=qq/2+Decimal('1e-12'): return True
    return False
TRUNC=8000  # Langfuse stores tool outputs only up to ~8,014 chars
def evidence_truncated(rec):
    return any(len(t['out'])>=TRUNC for t in rec['tools']) or any(len(x)>=TRUNC for p in rec['prev'] for x in p['tools'])
def derivable(v,dec,unit,nums):
    tol=Decimal(1).scaleb(-dec)/2+Decimal('1e-12'); t=v
    nums=[n for n in nums if n!=0][:120]
    for a in nums:
        for b in nums:
            if a is b: continue
            cands=[a+b,abs(a-b),a/b,a*b,abs(a-b)/b*100,a/b*100]
            if unit=='‱': cands+= [a/b*10000]
            for c in cands:
                if abs(abs(c)-t)<=tol: return True
    return False
def sigdigits(raw):
    d=raw.replace(',','').lstrip('+-').replace('.','').lstrip('0')
    return len(d)
def check(rec,text=None,ev=None):
    text=rec['output'] if text is None else text
    ev=evidence_values(rec) if ev is None else ev
    toks=[t for t in tokens(text) if sigdigits(t[2])>=3]
    supported=[]; pending=[]
    for t in toks:
        (supported if rounds_to(t[3],t[4],t[5],ev) else pending).append(t)
    sv=[t[3]*scale(t[5]) for t in supported]
    bad=[]
    for (s,e,raw,v,dec,unit) in pending:
        others=[x for x in sv if x!=v*scale(unit)]
        if derivable(v*scale(unit) if unit in('万','亿') else v,dec if unit not in('万','亿') else 0,unit,others): continue
        bad.append({'start':s,'end':e,'raw':raw,'unit':unit,'ctx':text[max(0,s-60):e+40]})
    return toks,bad
