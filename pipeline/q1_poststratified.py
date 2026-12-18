#!/usr/bin/env python3
"""Q1 sensitivity analysis: post-stratification by input provenance (human / scheduled / heartbeat / execution notice / other system message), day-cluster bootstrap and Wilson intervals. Read-only."""
import os
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(BASE)  # paths below are relative to the release root
import csv,collections,sqlite3,random,math
A='annotation/'
def rd(f): return list(csv.DictReader(open(A+f,encoding='utf-8-sig')))
S=[x['id'] for x in rd('sample_400.csv') if x['stratum_pop']=='success']+[x['id'] for x in rd('sample_ext800.csv') if x['stratum_pop']=='success']
fin={}
for x in rd('labels_final.csv'): fin[x['id']]=x['final']
for x in rd('labels_llm_ext.csv'): fin.setdefault(x['id'],x['label'])
for x in rd('adjudication_ext.csv'): fin[x['id']]=x['final']
db=sqlite3.connect('file:data/turns.db?mode=ro',uri=True)
def prov(kind,q):
    q=q or ''
    if kind=='cron' or q.startswith('[cron:'): return 'cron'
    if 'HEARTBEAT.md' in q[:300]: return 'heartbeat'
    if ('Exec completed' in q[:200] or 'Exec failed' in q[:200]): return 'exec_notice'
    if q.startswith('System'): return 'other_system_msg'
    return 'human'
meta={}
for i,k,q,d,sid in db.execute("select id,kind,q,date,sessionId from turns where success=1"):
    meta[i]=(prov(k,q),d,sid,k)
pop=collections.Counter(v[0] for v in meta.values()); N=sum(pop.values())
print('success population',N)
nS=len(S); kS=sum(1 for i in S if fin.get(i,'').startswith('silent'))
smp=collections.Counter(meta[i][0] for i in S); sil=collections.Counter(meta[i][0] for i in S if fin.get(i,'').startswith('silent'))
print(f"{'stratum':18}{'pop':>8}{'pop%':>7}{'n':>5}{'n%':>7}{'k':>4}{'rate%':>7}")
est=0
for h in pop:
    p=sil[h]/smp[h] if smp[h] else float('nan'); est+=pop[h]/N*(p if smp[h] else 0)
    print(f"{h:18}{pop[h]:8}{pop[h]/N*100:7.2f}{smp[h]:5}{smp[h]/nS*100:7.2f}{sil[h]:4}{p*100:7.2f}")
print('unweighted',kS/nS,'post-stratified by provenance',round(est*100,3))
# bootstrap: within-stratum resampling of day-clusters
random.seed(3); B=[];U=[]
byh=collections.defaultdict(lambda:collections.defaultdict(list))
for i in S: byh[meta[i][0]][meta[i][1]].append(fin.get(i,'').startswith('silent'))
allday=collections.defaultdict(list)
for i in S: allday[meta[i][1]].append(fin.get(i,'').startswith('silent'))
for _ in range(5000):
    e=0
    for h,days in byh.items():
        ks=list(days); s=[days[random.choice(ks)] for _ in ks]; n=sum(len(x) for x in s); e+=pop[h]/N*sum(sum(x) for x in s)/n
    B.append(e)
    ks=list(allday); s=[allday[random.choice(ks)] for _ in ks]; U.append(sum(sum(x) for x in s)/sum(len(x) for x in s))
B.sort();U.sort()
print('post-strat day-cluster 95%',round(B[125]*100,2),round(B[4875]*100,2))
print('unweighted day-cluster 95%',round(U[125]*100,2),round(U[4875]*100,2))
def wilson(k,n,z=1.96):
    p=k/n; d=1+z*z/n; c=p+z*z/(2*n); r=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)); return round((c-r)/d*100,2),round((c+r)/d*100,2)
print('wilson',wilson(kS,nS))
print('distinct days among the',kS,'silent failures:',len(set(meta[i][1] for i in S if fin.get(i,'').startswith('silent'))))
