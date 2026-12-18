#!/usr/bin/env python3
"""Request-level shares relative to the dashboard rule (Q2): of the failed attempts the dashboard counts, how many belong to a request later answered by a re-run; and the share of unanswered requests the dashboard never counts, under several readings. Read-only."""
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
        if cur and r[4] and r[4]==cur[-1][4] and cur[-1][5]==0 and r[3]-cur[-1][3]-(cur[-1][7] or 0)<30: cur.append(r)
        else:
            if cur: reqs.append(cur)
            cur=[r]
    if cur: reqs.append(cur)
dash=[(u,r) for u in reqs for r in u if r[5]==0 and not r[6]]
ans=sum(1 for u,r in dash if u[-1][5]==1)
print('dashboard-counted attempts',len(dash),'whose request was answered by a re-run',ans,'%.1f%%'%(100*ans/len(dash)))
fin=[u[-1] for u in reqs if u[-1][5]==0]; nv=sum(1 for r in fin if not r[6])
roK=collections.Counter(r[8] for r in fin if r[6])
print('failed final attempts',len(fin),'no output',nv,'with output by kind',dict(roK))
for nm,I in [('machine final-attempt',{'user':.75,'cron':.991,'system':1}),('human final-attempt',{'user':.769,'cron':.975,'system':.975}),('pooled 0.914',dict.fromkeys(['user','cron','system'],.914)),('July first pass 0.40',dict.fromkeys(['user','cron','system'],.40)),('July raw table 0.36',dict.fromkeys(['user','cron','system'],.36))]:
    hid=sum(roK[k]*I[k] for k in roK); print('  %-22s unanswered never counted by dashboard: %.0f/%.0f = %.1f%%'%(nm,hid,hid+nv,100*hid/(hid+nv)))
