#!/usr/bin/env python3
"""Request-level rates (Q2): collapse automatic re-runs (same session/user/kind, identical query, next attempt starting <30 s after the previous attempt ended) into one request whose outcome is the final attempt; compare attempt-level and request-level rates. Read-only."""
import os
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(BASE)  # paths below are relative to the release root
import sqlite3,collections
db=sqlite3.connect('file:data/turns.db?mode=ro',uri=True)
rows=db.execute("select id,sessionId,userId,epoch,q,success,has_out,latency,kind from turns where success is not null").fetchall()
by=collections.defaultdict(list)
for r in rows: by[(r[1],r[2],r[8])].append(r)
reqs=[]
for v in by.values():
    v.sort(key=lambda r:r[3]); cur=None
    for r in v:
        if cur and r[4] and r[4]==cur[-1][4] and cur[-1][5]==0 and r[3]-cur[-1][3]-(cur[-1][7] or 0)<30:
            cur.append(r)
        else:
            if cur: reqs.append(cur)
            cur=[r]
    if cur: reqs.append(cur)
I=593/649
def rates(units,final=True):
    n=len(units); f=nv=ro=0
    for u in units:
        r=u[-1] if final else u
        if r[5]==0:
            f+=1
            if r[6]: ro+=1
            else: nv+=1
    return n,f/n*100,nv/n*100,(nv+ro*I)/n*100
for scope in ['all','user','cron']:
    T=[r for r in rows if scope=='all' or r[8]==scope]
    R=[u for u in reqs if scope=='all' or u[0][8]==scope]
    n,fe,fn,fu=rates([[r] for r in T]); n2,fe2,fn2,fu2=rates(R)
    print(f"{scope:5} TURN n={n} F_exec={fe:.3f}% F_naive={fn:.3f}% F_user={fu:.3f}% x_exec={fe/fn:.2f} x_user={fu/fn:.2f}")
    print(f"{'':5} REQ  n={n2} F_exec={fe2:.3f}% F_naive={fn2:.3f}% F_user={fu2:.3f}% x_exec={fe2/fn2:.2f} x_user={fu2/fn2:.2f}  (multi-attempt requests {sum(len(u)>1 for u in R)})")
