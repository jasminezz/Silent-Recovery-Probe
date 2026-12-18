#!/usr/bin/env python3
"""Strictly forward-in-time replay of the probe reconciliation (Table 3 item 3, Appendix E). For each day D the detector runs at 00:30 of D+1 and sees only firings before that cutoff; it uses the schedule-inference rules of cron_probe.py unchanged. Usage: probe_forward_replay.py OUT.json. Read-only."""
import os
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(BASE)  # paths below are relative to the release root
import sys, sqlite3, collections, json
sys.path.insert(0,'pipeline')
import cron_probe as cp
db=sqlite3.connect('file:data/turns.db?mode=ro',uri=True)
tasks=collections.defaultdict(list)
for q,e in db.execute("select q,epoch from turns where kind='cron'"):
    n=cp.task_name_from_q(q)
    if n: tasks[n].append(e)
# hindsight (paper) windows
hind=[]; qual=set()
for n,es in tasks.items():
    r=cp.analyze_task(es)
    if not r or r['runs']<cp.MIN_RUNS or r['span_days']<3: continue
    qual.add(n)
    for w in r['miss_windows']: hind.append((n,w['from'],w['to'],w['missed']))
print('hindsight tasks',len(qual),'windows',len(hind),'missed',sum(w[3] for w in hind))
CN=8*3600
emin=min(min(v) for v in tasks.values()); emax=max(max(v) for v in tasks.values())
day0=int((emin+CN)//86400)*86400-CN  # CN midnight
cutoffs=[]; t=day0+86400+1800
while t<=emax+86400+1800: cutoffs.append(t); t+=86400
alerts=[]  # (cutoff, task, gap_from, kind)
seen=set()
for t in cutoffs:
    for n,es in tasks.items():
        hist=[e for e in es if e<t]
        if len(hist)<3: continue
        r=cp.analyze_task(hist)
        if not r or r['runs']<cp.MIN_RUNS or r['span_days']<3: continue
        bs=cp.collapse_bursts(hist)
        sched=[m for m,_,_ in r['schedule_classes']]
        # closed gaps that ended within the last day
        for w in r['miss_windows']:
            if w['to']>t-86400 and (n,w['from']) not in seen:
                seen.add((n,w['from'])); alerts.append((t,n,w['from'],'closed'))
        # open (overdue) gap: no firing since last, beyond largest schedule class tolerance
        last=bs[-1]; gap=t-last
        if gap>max(sched)*cp.CLUSTER_FACTOR and gap<=cp.GAP_CAP and (n,last) not in seen:
            seen.add((n,last)); alerts.append((t,n,last,'open'))
print('forward alerts',len(alerts),collections.Counter(a[3] for a in alerts))
# match hindsight windows to forward alerts (same task, same gap start)
amap={(a[1],a[2]):a for a in alerts}
lags=[]; det=0; detm=0; undet=[]
for n,f,to,k in hind:
    a=amap.get((n,f))
    if a:
        det+=1; detm+=k; lags.append(round((a[0]-f)/86400,2))
    else: undet.append((n,f,to,k))
print('hindsight windows detected forward',det,'/',len(hind),' missed-firings covered',detm,'/',sum(w[3] for w in hind))
lags.sort(); 
if lags: print('lag days (gap start -> alert) median',lags[len(lags)//2],'p90',lags[int(.9*len(lags))],'max',lags[-1])
# alerts not matching any hindsight window = would-be false alarms (or legit schedule changes per hindsight)
hk={(w[0],w[1]) for w in hind}
fa=[a for a in alerts if (a[1],a[2]) not in hk]
print('forward alerts with no hindsight counterpart',len(fa),'of',len(alerts))
from statistics import median
counts = collections.Counter(a[0] for a in alerts)
summary = dict(checks=len(cutoffs), alerting_checks=len(counts), total=len(alerts),
               median_per_check=median([counts[t] for t in cutoffs]) if cutoffs else None,
               median_when_alerting=median(counts.values()) if counts else None)
print('daily replay:', summary)
out=sys.argv[1] if len(sys.argv)>1 else 'analysis/probe_forward_replay.json'
json.dump({'summary':summary,'hind':hind,'alerts':alerts,'undetected':undet},open(out,'w'))
# detection delay as reported in the paper: from the first expected-but-missing firing
# (gap start + the duty's median gap) to the alert, over detected hindsight windows
lagx=[];kinds=collections.Counter()
for n,f,to,k in hind:
    a=amap.get((n,f))
    if not a: continue
    base=cp.analyze_task(tasks[n])['median_gap']; lagx.append((a[0]-(f+base))/3600); kinds[a[3]]+=1
lagx.sort()
if lagx: print('lag from first expected firing h: median %.1f p90 %.1f'%(lagx[len(lagx)//2],lagx[int(.9*len(lagx))]),'| alert kind among detected',dict(kinds))
