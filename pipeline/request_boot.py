#!/usr/bin/env python3
"""Per-request non-delivery factor with a day-block bootstrap 95% interval (Q2), under three readings of the delivery criterion. Same collapse rule as request_level.py. Read-only."""
import os
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(BASE)  # paths below are relative to the release root
import sqlite3,collections,random,sys
db=sqlite3.connect('file:data/turns.db?mode=ro',uri=True)
rows=db.execute("select id,sessionId,userId,epoch,q,success,has_out,latency,kind,date from turns where success is not null").fetchall()
by=collections.defaultdict(list)
for r in rows: by[(r[1],r[2],r[8])].append(r)
reqs=[]
for v in by.values():
    v.sort(key=lambda r:r[3]); cur=None
    for r in v:
        if cur and r[4] and r[4]==cur[-1][4] and cur[-1][5]==0 and r[3]-cur[-1][3]-(cur[-1][7] or 0)<30: cur.append(r)
        else:
            if cur: reqs.append(cur)
            cur=[r]
    if cur: reqs.append(cur)
print('requests',len(reqs))
# per day: n, naive, exec-with-output by kind  (date of first attempt)
D=collections.defaultdict(lambda: collections.Counter())
for u in reqs:
    f=u[-1]; d=u[0][9]; c=D[d]; c['n']+=1
    if f[5]==0:
        if f[6]: c['wo_'+f[8]]+=1
        else: c['naive']+=1
Is={'pooled .914':{'user':.914,'cron':.914,'system':.914},
    'machine final-attempt':{'user':.75,'cron':1.0,'system':1.0},
    'human final-attempt':{'user':.769,'cron':.975,'system':.975}}
def stat(cs,I):
    n=sum(c['n'] for c in cs); nv=sum(c['naive'] for c in cs)
    hid=sum(c['wo_'+k]*I[k] for c in cs for k in ('user','cron','system'))
    return (nv+hid)/n, (nv+hid)/nv
days=sorted(D); random.seed(7)
for nm,I in Is.items():
    r,f=stat([D[d] for d in days],I); bs=[]
    for _ in range(5000):
        s=[D[random.choice(days)] for _ in days]; bs.append(stat(s,I)[1])
    bs.sort(); print(f"{nm:22} rate {r*100:.3f}% factor {f:.2f}x  day-block 95% [{bs[125]:.1f}, {bs[4875]:.1f}]")
