#!/usr/bin/env python3
"""Q1 primary estimate: design-weighted silent-failure rate over the sampling design's strata (traffic class x calendar week, %Y-%W, Monday-start), with a stratified standard error. Read-only."""
import os
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(BASE)  # paths below are relative to the release root
import csv,collections,sqlite3,math,datetime
A='annotation/'
def rd(f): return list(csv.DictReader(open(A+f,encoding='utf-8-sig')))
rows=[x for x in rd('sample_400.csv') if x['stratum_pop']=='success']+[x for x in rd('sample_ext800.csv') if x['stratum_pop']=='success']
fin={}
for x in rd('labels_final.csv'): fin[x['id']]=x['final']
for x in rd('labels_llm_ext.csv'): fin.setdefault(x['id'],x['label'])
for x in rd('adjudication_ext.csv'): fin[x['id']]=x['final']
print('n',len(rows),'strata labels seen',collections.Counter(r['stratum'] for r in rows).most_common(4))
db=sqlite3.connect('file:data/turns.db?mode=ro',uri=True)
def wk(d):
    return datetime.date.fromisoformat(d).strftime("%Y-%W")
pop=collections.Counter()
for k,d in db.execute("select kind,date from turns where success=1"): pop[f"{k}|{wk(d)}"]+=1
N=sum(pop.values()); print('N',N,'strata',len(pop))
smp=collections.Counter(); sil=collections.Counter()
for r in rows:
    h=r['stratum']; smp[h]+=1; sil[h]+=fin.get(r['id'],'').startswith('silent')
miss=[h for h in smp if h not in pop]; print('sample strata not in pop',miss)
est=0; var=0
for h,n in smp.items():
    W=pop[h]/N; p=sil[h]/n; est+=W*p; var+=W*W*p*(1-p)/(n-1 if n>1 else 1)*(1-n/pop[h])
print('strata sampled',len(smp),'k',sum(sil.values()))
print('design-weighted %.3f%% SE %.3f pp'%(est*100,math.sqrt(var)*100))
cls=lambda c: c.split('|')[0]
for c in ['user','cron','system']:
    print(c,'sample %.1f%%'%(100*sum(v for h,v in smp.items() if cls(h)==c)/len(rows)),'pop %.1f%%'%(100*sum(v for h,v in pop.items() if cls(h)==c)/N))
