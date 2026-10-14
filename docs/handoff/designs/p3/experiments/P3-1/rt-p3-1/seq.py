# optional stopping: check after each new event (m=1..M); P(ever 'verified') vs single look at M
from scipy.stats import beta, binom
import numpy as np
def lo(x,n): return 0.0 if x<=0 else float(beta.ppf(0.05,x,n-x+1))
def up(x,n): return 1.0 if x>=n else float(beta.ppf(0.95,x+1,n-x))
for p in (0.3,0.4,0.5):
    for M in (10,20,30):
        # DP over x with absorbing 'verified'
        dist = {0:1.0}; ever=0.0
        for m in range(1,M+1):
            nd={}
            for x,pr in dist.items():
                for hit,q in ((1,p),(0,1-p)):
                    nd[x+hit]=nd.get(x+hit,0)+pr*q
            dist={}
            for x,pr in nd.items():
                if lo(x,m)>0.5: ever+=pr
                else: dist[x]=pr
        single=sum(binom.pmf(x,M,p) for x in range(M+1) if lo(x,M)>0.5)
        print(f"p={p} M={M} sequential P(ever verified)={ever:.4f} single-look={single:.4f}")
# clustering: events come in clusters of size c sharing detection outcome (same root cause, different tickets)
import itertools
rng=np.random.default_rng(80001)
for p in (0.4,0.5):
    for c in (1,2,3):
        m=10; n=200000
        k=int(np.ceil(m/c))
        hits=(rng.random((n,k))<p).astype(int)
        x=np.repeat(hits,c,axis=1)[:,:m].sum(axis=1)
        ver=np.mean([lo(int(v),m)>0.5 for v in x[:20000]])
        print(f"cluster p={p} c={c} m=10 P(verified)={ver:.4f}")
